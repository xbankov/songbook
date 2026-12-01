"""Per-song Guitar Pro tabs (#182)."""

import os
import uuid
from datetime import datetime, timezone

from app.database import get_db
from app.models.song import Song, SongTab
from app.schemas.song import SongTabDefaultUpdate, SongTabOut
from app.services.http import content_disposition
from app.services.song_tabs import (
    MAX_TAB_BYTES,
    remove_tab_file,
    save_tab_file,
    tab_checksum,
    tab_extension,
    tab_file_path,
    tab_storage_name,
)
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/songs/{song_id}/tabs", tags=["tabs"])


async def _require_song(db: AsyncSession, song_id: uuid.UUID) -> None:
    result = await db.execute(select(Song.id).where(Song.id == song_id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Song not found"
        )


async def _get_tab(db: AsyncSession, song_id: uuid.UUID, tab_id: uuid.UUID) -> SongTab:
    result = await db.execute(
        select(SongTab).where(SongTab.song_id == song_id, SongTab.id == tab_id)
    )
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
    await _require_song(db, song_id)

    original_name = os.path.basename((file.filename or "").strip()) or "tab.gp"
    if len(original_name) > 512:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file name is too long.",
        )
    extension = tab_extension(original_name)
    if extension is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose a Guitar Pro file (.gp3, .gp4, .gp5, .gpx or .gp).",
        )

    content = await file.read(MAX_TAB_BYTES + 1)
    if len(content) > MAX_TAB_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="That file is too large. The limit is 10 MB.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The file is empty."
        )

    tab_id = uuid.uuid4()
    storage_name = tab_storage_name(tab_id, extension)
    save_tab_file(storage_name, content)

    try:
        count = await db.execute(
            select(func.count()).select_from(SongTab).where(SongTab.song_id == song_id)
        )
        tab = SongTab(
            id=tab_id,
            song_id=song_id,
            filename=original_name,
            format=extension.lstrip("."),
            size=len(content),
            checksum=tab_checksum(content),
            storage_name=storage_name,
            is_default=count.scalar_one() == 0,
            created_at=datetime.now(timezone.utc),
        )
        db.add(tab)
        await db.flush()
        await db.refresh(tab)
    except Exception:
        remove_tab_file(storage_name)
        raise
    return tab


@router.patch("/{tab_id}", response_model=SongTabOut)
async def set_default_tab(
    song_id: uuid.UUID,
    tab_id: uuid.UUID,
    body: SongTabDefaultUpdate,
    db: AsyncSession = Depends(get_db),
):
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
            .execution_options(synchronize_session=False)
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
    tab = await _get_tab(db, song_id, tab_id)
    was_default = tab.is_default
    storage_name = tab.storage_name

    await db.delete(tab)
    await db.flush()

    if was_default:
        result = await db.execute(
            select(SongTab)
            .where(SongTab.song_id == song_id)
            .order_by(SongTab.created_at.asc(), SongTab.id.asc())
            .limit(1)
        )
        replacement = result.scalar_one_or_none()
        if replacement is not None:
            replacement.is_default = True
            await db.flush()

    remove_tab_file(storage_name)
    return {"status": "ok"}


@router.get("/{tab_id}/file")
async def download_tab(
    song_id: uuid.UUID,
    tab_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    tab = await _get_tab(db, song_id, tab_id)
    path = tab_file_path(tab.storage_name)
    if not os.path.exists(path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tab file not found"
        )
    return FileResponse(
        path,
        media_type="application/octet-stream",
        headers={"Content-Disposition": content_disposition(tab.filename)},
    )
