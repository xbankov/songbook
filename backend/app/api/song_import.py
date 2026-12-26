"""Song import from a URL, a ChordPro bundle or uploaded files."""

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.dependencies import DbSession
from app.models.catalog import CatalogSong
from app.models.song import Song, SongSource, SongTab, SongVersion
from app.schemas.song import SongOut
from app.services.batch_import import (
    MAX_UPLOAD_BYTES,
    BatchImportError,
    Upload,
    collect_entries,
    decode_text,
    mark_duplicates,
    parse_selection,
)
from app.services.converters import chordpro_body, parse_bulk_chordpro
from app.services.reference_list import (
    MAX_INPUT_BYTES,
    ReferenceListError,
    catalog_title_keys,
    mark_duplicate_references,
    match_catalog_references,
    parse_reference_list,
)
from app.services.scraper import SongImportError, detect_source, import_from_url
from app.services.song_tabs import build_tab
from app.services.spotify_links import find_links_for_new_songs
from app.services.tab_collection import (
    MATCHED,
    MAX_COLLECTION_UPLOAD_BYTES,
    MAX_COLLECTION_UPLOAD_LABEL,
    NEW,
    TabEntry,
    collect_uploads,
    library_matches,
    plan,
    read_entries,
)

router = APIRouter(prefix="/api/songs", tags=["songs"])


@router.post("/import", response_model=SongOut, status_code=status.HTTP_201_CREATED)
async def import_song(
    url: Annotated[str, Query(max_length=2048)], db: DbSession
) -> Song:
    try:
        song_model = await run_in_threadpool(import_from_url, url)
    except SongImportError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        ) from e
    body = chordpro_body(song_model)
    song = Song(
        title=song_model.title,
        artist=song_model.artist,
        capo=song_model.capo,
        key=song_model.key,
        body=body,
        metadata_={"imported_from": url},
    )
    db.add(song)
    await db.flush()
    await db.refresh(song)

    version = SongVersion(
        song_id=song.id,
        version=1,
        title=song.title,
        artist=song.artist,
        capo=song.capo,
        key=song.key,
        body=song.body,
    )
    db.add(version)
    db.add(
        SongSource(
            song_id=song.id,
            source_type=detect_source(url),
            source_url=url,
            fetched_at=datetime.now(UTC),
            content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
            parser_version="1",
        )
    )
    await find_links_for_new_songs(db, [song])
    await db.flush()
    await db.refresh(song)
    return song


@router.post(
    "/import/bulk", response_model=list[SongOut], status_code=status.HTTP_201_CREATED
)
async def bulk_import(
    body: str,
    db: DbSession,
) -> list[Song]:
    models = parse_bulk_chordpro(body)
    created = []
    for m in models:
        song = Song(
            title=m.title,
            artist=m.artist,
            capo=m.capo,
            key=m.key,
            body=chordpro_body(m),
        )
        db.add(song)
        await db.flush()
        version = SongVersion(
            song_id=song.id,
            version=1,
            title=song.title,
            artist=song.artist,
            capo=song.capo,
            key=song.key,
            body=song.body,
        )
        db.add(version)
        await db.flush()
        await db.refresh(song)
        created.append(song)
    await find_links_for_new_songs(db, created)
    await db.flush()
    return created


async def _read_uploads(files: list[UploadFile]) -> list[Upload]:
    """Read the request in chunks so one huge file cannot fill the memory."""
    uploads = []
    received = 0
    for file in files:
        chunks = []
        while chunk := await file.read(64 * 1024):
            received += len(chunk)
            if received > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "The upload is too large "
                        f"(max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)."
                    ),
                )
            chunks.append(chunk)
        uploads.append(Upload(name=file.filename or "song", data=b"".join(chunks)))
    return uploads


@router.post("/import/files")
async def import_files(
    response: Response,
    files: Annotated[list[UploadFile], File()],
    *,
    dry_run: Annotated[bool, Query()] = True,
    selected: Annotated[str | None, Query()] = None,
    db: DbSession,
) -> dict[str, Any]:
    """Preview (default) or import uploaded ChordPro/text files and zips (#29).

    The dry run lists every song found, its duplicates and errors, and saves
    nothing. The import reads the same upload again and creates only the
    selected entries; an entry with an error is reported, not saved.
    """
    uploads = await _read_uploads(files)
    try:
        entries = await run_in_threadpool(collect_entries, uploads)
        chosen = parse_selection(selected, len(entries))
    except BatchImportError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        ) from e

    songs = await db.execute(
        select(Song.title, Song.artist).where(Song.deleted_at.is_(None))
    )
    mark_duplicates(entries, songs.all())

    if dry_run:
        return {"entries": [entry.preview() for entry in entries]}

    response.status_code = status.HTTP_201_CREATED
    created: list[Song] = []
    skipped = []
    for entry in entries:
        if entry.index not in chosen:
            continue
        if entry.error:
            skipped.append({"index": entry.index, "reason": entry.error})
            continue
        song = Song(
            title=entry.title,
            artist=entry.artist or "Unknown",
            capo=entry.capo,
            key=entry.key,
            body=entry.body,
            metadata_={"imported_from": entry.filename},
        )
        db.add(song)
        await db.flush()
        version = SongVersion(
            song_id=song.id,
            version=1,
            title=song.title,
            artist=song.artist,
            capo=song.capo,
            key=song.key,
            body=song.body,
        )
        db.add(version)
        await db.flush()
        await db.refresh(song)
        created.append(song)
    await find_links_for_new_songs(db, created)
    await db.flush()
    imported = [SongOut.model_validate(song) for song in created]
    return {"imported": imported, "skipped": skipped}


# Starlette caps a text form field at 1 MB by default; raise it so pasted text
# gets the same limit as an uploaded file.
@router.post("/import/references", form_limits={"max_part_size": MAX_INPUT_BYTES})
async def preview_reference_list(
    db: DbSession,
    file: Annotated[UploadFile | None, File()] = None,
    text: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    """Rows read from a pasted or uploaded list of song references.

    Accepts "Artist - Title" lines, a URL list, a CSV/TSV table or a browser
    bookmarks export. Each row carries its own error, so the user can fix
    the bad lines, and is marked when the library or an earlier row already
    has its song. The other rows are matched to the song catalog by title
    and artist, unless they carry a URL. Nothing is saved.
    """
    if (file is None) == (text is None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Send a file or pasted text, but not both.",
        )
    if file is None:
        filename, source = None, text or ""
    else:
        filename, source = file.filename, await _read_list_file(file)
    try:
        result = await run_in_threadpool(parse_reference_list, source, filename)
    except ReferenceListError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        ) from e
    live = Song.deleted_at.is_(None)
    songs = await db.execute(
        select(Song.id, Song.title, Song.artist).where(live).order_by(Song.created_at)
    )
    sources = await db.execute(
        select(SongSource.song_id, SongSource.source_url)
        .join(Song, SongSource.song_id == Song.id)
        .where(live, SongSource.source_url.is_not(None))
        .order_by(Song.created_at)
    )
    mark_duplicate_references(result.rows, songs.all(), sources.all())
    catalog_songs: list[CatalogSong] = []
    if title_keys := catalog_title_keys(result.rows):
        catalog_songs = list(
            await db.scalars(
                select(CatalogSong)
                .where(CatalogSong.title_key.in_(title_keys))
                .order_by(
                    CatalogSong.popularity.desc().nulls_last(),
                    CatalogSong.wikidata_id,
                )
            )
        )
    match_catalog_references(result.rows, catalog_songs)
    return {
        "format": result.format,
        "rows": [row.preview() for row in result.rows],
    }


async def _read_list_file(file: UploadFile) -> str:
    # Read one byte over the limit so a larger file is refused, not cut.
    data = await file.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The list is too large (max {MAX_INPUT_BYTES // 1024**2} MB).",
        )
    try:
        return decode_text(data)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        ) from e


def _read_tab_entries(files: list[UploadFile]) -> list[TabEntry]:
    received = sum(file.size or 0 for file in files)
    if received > MAX_COLLECTION_UPLOAD_BYTES:
        msg = f"The upload is too large (max {MAX_COLLECTION_UPLOAD_LABEL})."
        raise BatchImportError(msg)
    uploads = collect_uploads([(file.filename or "tab", file.file) for file in files])
    return read_entries(uploads)


async def _song_with_version(db: AsyncSession, entry: TabEntry) -> Song:
    song = Song(
        title=entry.title,
        artist=entry.artist,
        capo=0,
        key=None,
        body="",
        metadata_={"imported_from": entry.filename},
    )
    db.add(song)
    await db.flush()
    db.add(
        SongVersion(
            song_id=song.id,
            version=1,
            title=song.title,
            artist=song.artist,
            capo=song.capo,
            key=song.key,
            body=song.body,
        )
    )
    return song


async def _lock_matches(
    db: AsyncSession, matches: dict[tuple[str, str], uuid.UUID]
) -> dict[tuple[str, str], uuid.UUID]:
    """Lock the matched songs; one that was deleted meanwhile is dropped.

    A single tab upload takes the same lock, so tab counts and defaults stay
    consistent.
    """
    if not matches:
        return matches
    locked = await db.execute(
        select(Song.id)
        .where(Song.id.in_(sorted(set(matches.values()))), Song.deleted_at.is_(None))
        .with_for_update()
    )
    kept = set(locked.scalars().all())
    return {key: song_id for key, song_id in matches.items() if song_id in kept}


async def _tab_checksums(
    db: AsyncSession, song_ids: set[uuid.UUID]
) -> dict[uuid.UUID, set[str]]:
    """The checksums of the tabs each song already has."""
    checksums: dict[uuid.UUID, set[str]] = {song_id: set() for song_id in song_ids}
    if song_ids:
        tabs = await db.execute(
            select(SongTab.song_id, SongTab.checksum).where(
                SongTab.song_id.in_(sorted(song_ids))
            )
        )
        for song_id, checksum in tabs.all():
            checksums[song_id].add(checksum)
    return checksums


async def _attach_tabs(
    db: AsyncSession, entries: list[TabEntry], library_tabs: dict[uuid.UUID, set[str]]
) -> dict[str, Any]:
    """Save the planned files, each on its song or on a new one."""
    imported = []
    skipped = []
    created: dict[int, Song] = {}
    for entry in entries:
        if entry.status not in (NEW, MATCHED):
            reason = entry.error or "This file is already attached to the song."
            skipped.append({"index": entry.index, "reason": reason})
            continue
        if entry.status == NEW:
            song = await _song_with_version(db, entry)
            created[entry.index] = song
            song_id = song.id
        elif entry.song_id is not None:
            song_id = entry.song_id
        else:
            song_id = created[entry.same_as].id
        tab_count = len(library_tabs.setdefault(song_id, set()))
        db.add(
            build_tab(song_id, entry.filename, entry.data, is_default=tab_count == 0)
        )
        library_tabs[song_id].add(entry.checksum)
        await db.flush()
        imported.append(
            {
                "index": entry.index,
                "song_id": str(song_id),
                "title": entry.title,
                "artist": entry.artist,
                "new_song": entry.status == NEW,
                "existing_song": entry.song_id is not None,
            }
        )
    await find_links_for_new_songs(db, list(created.values()))
    await db.flush()
    return {"imported": imported, "skipped": skipped}


@router.post("/import/guitar-pro")
async def import_guitar_pro(
    response: Response,
    files: Annotated[list[UploadFile], File()],
    *,
    dry_run: Annotated[bool, Query()] = True,
    selected: Annotated[str | None, Query()] = None,
    db: DbSession,
) -> dict[str, Any]:
    """Preview (default) or import a Guitar Pro collection, one song per file.

    Each file attaches to the library song with the same title and artist,
    or creates a new song with no lyrics. The dry run reports every file as
    new, matched, duplicate (already attached), unreadable or rejected, and
    saves nothing. The import plans only the selected files, so a file that
    shares a song with an unselected one still gets that song.
    """
    try:
        entries = await run_in_threadpool(_read_tab_entries, files)
        chosen = parse_selection(selected, len(entries))
    except BatchImportError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        ) from e
    if not dry_run:
        entries = [entry for entry in entries if entry.index in chosen]

    songs = await db.execute(
        select(Song.id, Song.title, Song.artist)
        .where(Song.deleted_at.is_(None))
        .order_by(Song.created_at.asc(), Song.id.asc())
    )
    matches = library_matches(entries, songs.all())
    if not dry_run:
        matches = await _lock_matches(db, matches)
    library_tabs = await _tab_checksums(db, set(matches.values()))
    plan(entries, matches, library_tabs)

    if dry_run:
        return {"entries": [entry.preview() for entry in entries]}

    response.status_code = status.HTTP_201_CREATED
    return await _attach_tabs(db, entries, library_tabs)
