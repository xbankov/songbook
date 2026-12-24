import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from app.database import get_db
from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.schemas.songbook import (
    SongbookCreate,
    SongbookDetailOut,
    SongbookEntryOut,
    SongbookEntryUpdate,
    SongbookOrderUpdate,
    SongbookOut,
    SongbookPrintPreset,
    SongbookPrintSettings,
    SongbookUpdate,
)
from app.services.print_presets import PRINT_PRESETS
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

TWO_COLUMNS = 2

router = APIRouter(prefix="/api/songbooks", tags=["songbooks"])


async def _load_entry(
    db: AsyncSession, songbook_id: uuid.UUID, entry_id: uuid.UUID
) -> SongbookEntry:
    """The entry, or 404 when it, its songbook or its song is deleted."""
    result = await db.execute(
        select(SongbookEntry)
        .join(SongbookEntry.songbook)
        .join(SongbookEntry.song)
        .where(
            SongbookEntry.id == entry_id,
            SongbookEntry.songbook_id == songbook_id,
            Songbook.deleted_at.is_(None),
            Song.deleted_at.is_(None),
        )
    )
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Entry not found"
        )
    return entry


@router.get("", response_model=list[SongbookOut])
async def list_songbooks(
    sort: str = Query("updated_at"),
    order: str = Query("desc"),
    db: AsyncSession = Depends(get_db),
) -> Sequence[Songbook]:
    query = select(Songbook).where(Songbook.deleted_at.is_(None))
    sort_col = getattr(Songbook, sort, Songbook.updated_at)
    if order == "asc":
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())
    result = await db.execute(query)
    return result.scalars().all()


@router.post("", response_model=SongbookOut, status_code=status.HTTP_201_CREATED)
async def create_songbook(
    body: SongbookCreate, db: AsyncSession = Depends(get_db)
) -> Songbook:
    songbook = Songbook(**body.model_dump())
    db.add(songbook)
    await db.flush()
    await db.refresh(songbook)
    return songbook


# Declared before "/{songbook_id}" so the path is not read as a songbook id.
@router.get("/print-presets", response_model=list[SongbookPrintPreset])
async def list_print_presets() -> tuple[SongbookPrintPreset, ...]:
    return PRINT_PRESETS


@router.get("/{songbook_id}", response_model=SongbookDetailOut)
async def get_songbook(
    songbook_id: uuid.UUID, db: AsyncSession = Depends(get_db)
) -> Songbook:
    result = await db.execute(
        select(Songbook)
        .where(Songbook.id == songbook_id, Songbook.deleted_at.is_(None))
        .options(selectinload(Songbook.entries).selectinload(SongbookEntry.song))
    )
    songbook = result.scalar_one_or_none()
    if not songbook:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Songbook not found"
        )
    return songbook


@router.put("/{songbook_id}", response_model=SongbookOut)
async def update_songbook(
    songbook_id: uuid.UUID, body: SongbookUpdate, db: AsyncSession = Depends(get_db)
) -> Songbook:
    result = await db.execute(
        select(Songbook).where(
            Songbook.id == songbook_id, Songbook.deleted_at.is_(None)
        )
    )
    songbook = result.scalar_one_or_none()
    if not songbook:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Songbook not found"
        )
    changes = body.model_dump(exclude_unset=True)
    # Required column: an explicit null means "leave unchanged".
    if changes.get("name", "") is None:
        changes.pop("name")
    if "print_settings" in changes:
        # Store only the values that were set, so the others keep following
        # the global settings; nothing set means no settings of its own.
        stored = (
            body.print_settings.model_dump(exclude_none=True)
            if body.print_settings
            else {}
        )
        changes["print_settings"] = stored or None
    for field, value in changes.items():
        setattr(songbook, field, value)
    songbook.updated_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(songbook)
    return songbook


@router.delete("/{songbook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_songbook(
    songbook_id: uuid.UUID, db: AsyncSession = Depends(get_db)
) -> None:
    result = await db.execute(
        select(Songbook).where(
            Songbook.id == songbook_id, Songbook.deleted_at.is_(None)
        )
    )
    songbook = result.scalar_one_or_none()
    if not songbook:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Songbook not found"
        )
    # The row and its entries stay, so sync clients learn of the delete.
    songbook.deleted_at = datetime.now(UTC)
    await db.flush()


@router.post(
    "/{songbook_id}/songs",
    response_model=SongbookEntryOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_song_to_songbook(
    songbook_id: uuid.UUID,
    song_id: uuid.UUID,
    sort_order: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> SongbookEntry:
    songbook_result = await db.execute(
        select(Songbook).where(
            Songbook.id == songbook_id, Songbook.deleted_at.is_(None)
        )
    )
    songbook = songbook_result.scalar_one_or_none()
    if not songbook:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Songbook not found"
        )
    song_result = await db.execute(
        select(Song).where(Song.id == song_id, Song.deleted_at.is_(None))
    )
    song = song_result.scalar_one_or_none()
    if not song:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Song not found"
        )
    if sort_order is None:
        result = await db.execute(
            select(SongbookEntry)
            .where(SongbookEntry.songbook_id == songbook_id)
            .order_by(SongbookEntry.sort_order.desc())
            .limit(1)
        )
        last_entry = result.scalar_one_or_none()
        sort_order = (last_entry.sort_order + 1) if last_entry else 0
    default_columns = SongbookPrintSettings.model_validate(
        songbook.print_settings or {}
    ).default_columns
    entry = SongbookEntry(
        songbook_id=songbook_id,
        song_id=song_id,
        sort_order=sort_order,
        double_column=1 if default_columns == TWO_COLUMNS else 0,
    )
    songbook.updated_at = datetime.now(UTC)
    db.add(entry)
    await db.flush()
    await db.refresh(entry)
    return entry


@router.put("/{songbook_id}/order", response_model=SongbookDetailOut)
async def reorder_songbook(
    songbook_id: uuid.UUID,
    body: SongbookOrderUpdate,
    db: AsyncSession = Depends(get_db),
) -> Songbook:
    result = await db.execute(
        select(Songbook)
        .where(Songbook.id == songbook_id, Songbook.deleted_at.is_(None))
        .options(selectinload(Songbook.entries).selectinload(SongbookEntry.song))
    )
    songbook = result.scalar_one_or_none()
    if not songbook:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Songbook not found"
        )
    entries = {entry.id: entry for entry in songbook.visible_entries}
    if len(body.entry_ids) != len(entries) or set(body.entry_ids) != set(entries):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="entry_ids must contain every entry exactly once",
        )
    reordered = [entries[entry_id] for entry_id in body.entry_ids]
    for index, entry in enumerate(songbook.with_hidden_entries(reordered)):
        entry.sort_order = index
    songbook.updated_at = datetime.now(UTC)
    # No refresh: it would reload the entries without their songs, and the
    # response needs both.
    await db.flush()
    return songbook


@router.delete(
    "/{songbook_id}/songs/{entry_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_song_from_songbook(
    songbook_id: uuid.UUID, entry_id: uuid.UUID, db: AsyncSession = Depends(get_db)
) -> None:
    entry = await _load_entry(db, songbook_id, entry_id)
    songbook = await db.get(Songbook, songbook_id)
    if songbook:
        songbook.updated_at = datetime.now(UTC)
    await db.delete(entry)
    await db.flush()


@router.put("/{songbook_id}/songs/{entry_id}", response_model=SongbookEntryOut)
async def update_songbook_entry(
    songbook_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: SongbookEntryUpdate,
    db: AsyncSession = Depends(get_db),
) -> SongbookEntry:
    entry = await _load_entry(db, songbook_id, entry_id)
    data = body.model_dump(exclude_none=True)
    # Capo is nullable: a null that was sent means "follow the song's capo".
    if "capo" in body.model_fields_set:
        data["capo"] = body.capo
    if "double_column" in data:
        data["double_column"] = 1 if data["double_column"] else 0
    for field, value in data.items():
        setattr(entry, field, value)
    songbook = await db.get(Songbook, songbook_id)
    if songbook:
        songbook.updated_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(entry)
    return entry
