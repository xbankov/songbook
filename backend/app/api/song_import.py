"""Song import from a URL, a ChordPro bundle or uploaded files."""

import hashlib
from datetime import datetime, timezone

from app.database import get_db
from app.models.song import Song, SongSource, SongVersion
from app.schemas.song import SongOut
from app.services.batch_import import (
    MAX_UPLOAD_BYTES,
    BatchImportError,
    Upload,
    collect_entries,
    mark_duplicates,
    parse_selection,
)
from app.services.converters import chordpro_body, parse_bulk_chordpro
from app.services.scraper import SongImportError, detect_source, import_from_url
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

router = APIRouter(prefix="/api/songs", tags=["songs"])


@router.post("/import", response_model=SongOut, status_code=status.HTTP_201_CREATED)
async def import_song(
    url: str = Query(..., max_length=2048), db: AsyncSession = Depends(get_db)
):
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
            fetched_at=datetime.now(timezone.utc),
            content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
            parser_version="1",
        )
    )
    await db.flush()
    await db.refresh(song)
    return song


@router.post(
    "/import/bulk", response_model=list[SongOut], status_code=status.HTTP_201_CREATED
)
async def bulk_import(
    body: str,
    db: AsyncSession = Depends(get_db),
):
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
    files: list[UploadFile] = File(...),
    dry_run: bool = Query(True),
    selected: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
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

    songs = await db.execute(select(Song.title, Song.artist))
    mark_duplicates(entries, songs.all())

    if dry_run:
        return {"entries": [entry.preview() for entry in entries]}

    response.status_code = status.HTTP_201_CREATED
    imported = []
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
        imported.append(SongOut.model_validate(song))
    return {"imported": imported, "skipped": skipped}
