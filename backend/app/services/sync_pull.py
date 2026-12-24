"""Read the sync feed for offline clients: cursors and pulls.

See docs/sync-protocol.md for the contract. A cursor holds the library
epoch and the last `seq` a client has seen; a cursor from another epoch
means the library was restored and the client must sync from the start.
"""

import base64
import binascii
import logging
import uuid
from dataclasses import dataclass

from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange, SyncState
from app.schemas.song import SongOut
from app.schemas.sync import (
    MAX_SEQ,
    SyncDelete,
    SyncPullOut,
    SyncSongbook,
    SyncUpsert,
)
from app.services.sync_changes import SYNC_LOCK_ID
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload, selectinload

logger = logging.getLogger(__name__)

# Far longer than any cursor the server writes, short enough that decoding a
# hostile value costs nothing.
MAX_CURSOR_LENGTH = 128


class CursorReset(Exception):
    """The client's cursor is unreadable or from another epoch."""


@dataclass(frozen=True)
class Cursor:
    epoch: uuid.UUID
    seq: int


def encode_cursor(cursor: Cursor) -> str:
    raw = f"{cursor.epoch.hex}:{cursor.seq}".encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(value: str) -> Cursor:
    """Read a cursor written by `encode_cursor`, or raise `CursorReset`."""
    if len(value) > MAX_CURSOR_LENGTH:
        msg = "The cursor is too long."
        raise CursorReset(msg)
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        epoch_hex, seq_text = raw.decode("ascii").split(":")
        epoch = uuid.UUID(hex=epoch_hex)
        if not seq_text.isdigit():
            msg = "seq is not a non-negative integer"
            raise ValueError(msg)
        seq = int(seq_text)
        # A larger seq cannot be compared in the database.
        if seq > MAX_SEQ:
            msg = "seq is larger than the seq column allows"
            raise ValueError(msg)
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        msg = "The cursor cannot be read."
        raise CursorReset(msg) from error
    return Cursor(epoch=epoch, seq=seq)


async def current_epoch(db: AsyncSession) -> uuid.UUID:
    epoch = (
        await db.execute(select(SyncState.epoch).where(SyncState.id == 1))
    ).scalar_one_or_none()
    if epoch is None:
        # The migration writes this row and every restore rewrites it, so a
        # missing row means the database was changed by hand.
        msg = "sync_state has no epoch; run `python -m app.sync_epoch` to write one"
        raise RuntimeError(msg)
    return epoch


def check_cursor(value: str | None, epoch: uuid.UUID) -> int:
    """The last seq the client has seen, or 0 when it has no cursor yet."""
    if not value:
        return 0
    cursor = decode_cursor(value)
    if cursor.epoch != epoch:
        msg = "The library was restored since the cursor was written."
        raise CursorReset(msg)
    return cursor.seq


async def _load_songs(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, Song]:
    if not ids:
        return {}
    result = await db.execute(
        select(Song)
        .where(Song.id.in_(ids))
        .options(noload(Song.versions), noload(Song.songbook_entries))
        # A song already loaded for a songbook entry holds only what that
        # entry needs; reload it whole.
        .execution_options(populate_existing=True)
    )
    return {song.id: song for song in result.scalars()}


async def _load_songbooks(
    db: AsyncSession, ids: list[uuid.UUID]
) -> dict[uuid.UUID, Songbook]:
    if not ids:
        return {}
    # Entries only need their song's deleted_at to tell if they are hidden.
    entry_song = selectinload(Songbook.entries).selectinload(SongbookEntry.song)
    result = await db.execute(
        select(Songbook)
        .where(Songbook.id.in_(ids))
        .options(
            entry_song.load_only(Song.id, Song.deleted_at),
            entry_song.noload(Song.versions),
            entry_song.noload(Song.songbook_entries),
            entry_song.noload(Song.tags),
        )
    )
    return {songbook.id: songbook for songbook in result.scalars()}


def _change_out(
    change: SyncChange, record: Song | Songbook | None
) -> SyncUpsert | SyncDelete:
    if record is None or record.deleted_at is not None or change.deleted:
        if record is None and not change.deleted:
            # Only a bulk delete that skipped the ORM can leave a live feed row
            # without its record. The client should drop its copy either way.
            logger.warning(
                "Sync feed row %s %s has no record; sending it as deleted",
                change.entity_type,
                change.entity_id,
            )
        deleted_at = record.deleted_at if record is not None else None
        return SyncDelete(
            type=change.entity_type,
            id=change.entity_id,
            seq=change.seq,
            deleted_at=deleted_at or change.changed_at,
        )
    data = (
        SongOut.model_validate(record)
        if isinstance(record, Song)
        else SyncSongbook.model_validate(record)
    )
    return SyncUpsert(
        type=change.entity_type, id=change.entity_id, seq=change.seq, data=data
    )


async def pull_changes(db: AsyncSession, since: str | None, limit: int) -> SyncPullOut:
    """Up to `limit` changes after the cursor `since`, in `seq` order."""
    # Waits for writers that hold the feed lock, and keeps new ones from
    # committing until this transaction ends, so the feed and the records
    # read below describe the same moment. Readers do not block each other.
    await db.execute(
        text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": SYNC_LOCK_ID}
    )
    epoch = await current_epoch(db)
    after = check_cursor(since, epoch)

    result = await db.execute(
        select(SyncChange)
        .where(SyncChange.seq > after)
        .order_by(SyncChange.seq)
        .limit(limit + 1)
    )
    changes = list(result.scalars())
    has_more = len(changes) > limit
    changes = changes[:limit]

    songs = await _load_songs(
        db, [c.entity_id for c in changes if c.entity_type == "song"]
    )
    songbooks = await _load_songbooks(
        db, [c.entity_id for c in changes if c.entity_type == "songbook"]
    )
    records: dict[str, dict[uuid.UUID, Song] | dict[uuid.UUID, Songbook]] = {
        "song": songs,
        "songbook": songbooks,
    }
    out = [
        _change_out(change, records[change.entity_type].get(change.entity_id))
        for change in changes
    ]
    last_seq = changes[-1].seq if changes else after
    return SyncPullOut(
        cursor=encode_cursor(Cursor(epoch=epoch, seq=last_seq)),
        has_more=has_more,
        changes=out,
    )
