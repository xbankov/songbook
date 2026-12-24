"""Per-song scores and tabs: Guitar Pro, MusicXML and MIDI files."""

import uuid
from collections.abc import Sequence

from app.database import get_db
from app.models.song import Song, SongTab
from app.schemas.song import SongTabDefaultUpdate, SongTabOut
from app.services.http import content_disposition
from app.services.song_tabs import (
    MAX_TAB_BYTES,
    MAX_TAB_LABEL,
    MAX_TABS_PER_SONG,
    MIDI_FORMAT,
    UNSUPPORTED_TAB_MESSAGE,
    InvalidScoreFileError,
    build_tab,
    check_tab_content,
    playable_score,
    tab_checksum,
    tab_format,
)
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

MUSICXML_MEDIA_TYPE = "application/vnd.recordare.musicxml+xml"
MAX_FILE_NAME_LENGTH = 512  # the length of the file name column

router = APIRouter(prefix="/api/songs/{song_id}/tabs", tags=["tabs"])


async def _require_song(
    db: AsyncSession, song_id: uuid.UUID, *, lock: bool = False
) -> None:
    query = select(Song.id).where(Song.id == song_id, Song.deleted_at.is_(None))
    if lock:
        # Serialize tab mutations for one song. Upload/default/delete changes
        # then see a consistent set and cannot race the partial unique index.
        query = query.with_for_update()
    result = await db.execute(query)
    if result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Song not found"
        )


async def _get_tab(
    db: AsyncSession,
    song_id: uuid.UUID,
    tab_id: uuid.UUID,
    *,
    include_content: bool = False,
) -> SongTab:
    query = (
        select(SongTab)
        .join(SongTab.song)
        .where(
            SongTab.song_id == song_id, SongTab.id == tab_id, Song.deleted_at.is_(None)
        )
    )
    if not include_content:
        query = query.options(defer(SongTab.content))
    result = await db.execute(query)
    tab = result.scalar_one_or_none()
    if tab is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tab not found"
        )
    return tab


@router.get("", response_model=list[SongTabOut])
async def list_tabs(
    song_id: uuid.UUID, db: AsyncSession = Depends(get_db)
) -> Sequence[SongTab]:
    await _require_song(db, song_id)
    result = await db.execute(
        select(SongTab)
        .where(SongTab.song_id == song_id)
        .options(defer(SongTab.content))
        .order_by(
            SongTab.is_default.desc(),
            SongTab.created_at.asc(),
            SongTab.id.asc(),
        )
    )
    return result.scalars().all()


@router.post("", response_model=SongTabOut, status_code=status.HTTP_201_CREATED)
async def upload_tab(
    song_id: uuid.UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> SongTab:
    await _require_song(db, song_id, lock=True)

    original_name = (file.filename or "").strip().rsplit("/", 1)[-1] or "tab.gp"
    if "\x00" in original_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file name contains invalid characters.",
        )
    if len(original_name) > MAX_FILE_NAME_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file name is too long.",
        )
    file_format = tab_format(original_name)
    if file_format is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=UNSUPPORTED_TAB_MESSAGE
        )

    content = await file.read(MAX_TAB_BYTES + 1)
    if len(content) > MAX_TAB_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"That file is too large. The limit is {MAX_TAB_LABEL}.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The file is empty."
        )
    try:
        # Parsing is CPU work; keep it off the event loop.
        await run_in_threadpool(check_tab_content, file_format, content)
    except InvalidScoreFileError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error

    checksum = tab_checksum(content)
    existing = await db.execute(
        select(SongTab).where(SongTab.song_id == song_id, SongTab.checksum == checksum)
    )
    duplicate = existing.scalar_one_or_none()
    if duplicate is not None:
        # An upload retry after a lost response must not add a second row.
        return duplicate

    count = await db.execute(
        select(func.count()).select_from(SongTab).where(SongTab.song_id == song_id)
    )
    tab_count = count.scalar_one()
    if tab_count >= MAX_TABS_PER_SONG:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A song can have at most {MAX_TABS_PER_SONG} tabs.",
        )
    tab = build_tab(song_id, original_name, content, is_default=tab_count == 0)
    db.add(tab)
    await db.flush()
    await db.refresh(tab)
    return tab


@router.patch("/{tab_id}", response_model=SongTabOut)
async def set_default_tab(
    song_id: uuid.UUID,
    tab_id: uuid.UUID,
    body: SongTabDefaultUpdate,
    db: AsyncSession = Depends(get_db),
) -> SongTab:
    await _require_song(db, song_id, lock=True)
    tab = await _get_tab(db, song_id, tab_id)
    if not body.is_default:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose another tab as the default instead.",
        )
    if not tab.is_default:
        await db.execute(
            update(SongTab)
            .where(
                SongTab.song_id == song_id,
                SongTab.id != tab_id,
                SongTab.is_default.is_(True),
            )
            .values(is_default=False)
            .execution_options(synchronize_session="fetch")
        )
        tab.is_default = True
        await db.flush()
        await db.refresh(tab)
    return tab


@router.delete("/{tab_id}", status_code=status.HTTP_200_OK)
async def delete_tab(
    song_id: uuid.UUID,
    tab_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await _require_song(db, song_id, lock=True)
    tab = await _get_tab(db, song_id, tab_id)
    was_default = tab.is_default

    await db.delete(tab)
    await db.flush()

    if was_default:
        result = await db.execute(
            select(SongTab)
            .where(SongTab.song_id == song_id)
            .options(defer(SongTab.content))
            .order_by(SongTab.created_at.asc(), SongTab.id.asc())
            .limit(1)
        )
        replacement = result.scalar_one_or_none()
        if replacement is not None:
            replacement.is_default = True
            await db.flush()

    return {"status": "ok"}


@router.get("/{tab_id}/file")
async def download_tab(
    song_id: uuid.UUID,
    tab_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Response:
    tab = await _get_tab(db, song_id, tab_id, include_content=True)
    return Response(
        content=tab.content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": content_disposition(tab.filename)},
    )


@router.get("/{tab_id}/score")
async def play_tab(
    song_id: uuid.UUID,
    tab_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """The file in a form the score player reads; MIDI comes back as MusicXML."""
    tab = await _get_tab(db, song_id, tab_id, include_content=True)
    try:
        # Converting MIDI is CPU work; keep it off the event loop.
        content = await run_in_threadpool(playable_score, tab)
    except InvalidScoreFileError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"This file cannot be played: {error}",
        ) from error
    media_type = (
        MUSICXML_MEDIA_TYPE if tab.format == MIDI_FORMAT else "application/octet-stream"
    )
    return Response(content=content, media_type=media_type)
