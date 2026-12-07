"""Per-song scores and tabs: Guitar Pro and MusicXML files (#182)."""

import os
import uuid
from datetime import datetime, timezone

from app.database import get_db
from app.models.song import Song, SongTab
from app.schemas.song import SongTabDefaultUpdate, SongTabOut
from app.services.http import content_disposition
from app.services.song_tabs import (
    MAX_TAB_BYTES,
    MAX_TAB_LABEL,
    MAX_TABS_PER_SONG,
    UNSUPPORTED_TAB_MESSAGE,
    InvalidScoreFile,
    check_tab_content,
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

router = APIRouter(prefix="/api/songs/{song_id}/tabs", tags=["tabs"])


async def _require_song(
    db: AsyncSession, song_id: uuid.UUID, *, lock: bool = False
) -> None:
    query = select(Song.id).where(Song.id == song_id)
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
    query = select(SongTab).where(SongTab.song_id == song_id, SongTab.id == tab_id)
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
async def list_tabs(song_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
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
):
    await _require_song(db, song_id, lock=True)

    original_name = os.path.basename((file.filename or "").strip()) or "tab.gp"
    if "\x00" in original_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file name contains invalid characters.",
        )
    if len(original_name) > 512:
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
    except InvalidScoreFile as error:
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
    tab = SongTab(
        id=uuid.uuid4(),
        song_id=song_id,
        filename=original_name,
        format=file_format,
        size=len(content),
        checksum=checksum,
        content=content,
        is_default=tab_count == 0,
        created_at=datetime.now(timezone.utc),
    )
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
):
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
):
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
):
    tab = await _get_tab(db, song_id, tab_id, include_content=True)
    return Response(
        content=tab.content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": content_disposition(tab.filename)},
    )
