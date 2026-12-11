"""Record every song and songbook change in the sync feed (`sync_changes`).

The hook runs on every ORM flush, so the REST API, imports, song packs and
future endpoints all feed the same table without calling anything. Changes
to a song's tags or versions, and to a songbook's entries, count as changes
to the song or songbook, because sync sends each record whole.

Bulk `update()`/`delete()` statements bypass the flush and are not recorded;
change songs and songbooks through ORM objects.
"""

import uuid

from app.models.song import Song, SongVersion
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange, sync_changes_seq
from sqlalchemy import event, func, inspect, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, UOWTransaction

# Arbitrary constant key for pg_advisory_xact_lock ("syncfeed" in ASCII hex).
SYNC_LOCK_ID = 0x73796E6366656564

# Relationships whose changes alter the synced record, besides its columns.
_SYNCED_RELATIONSHIPS: dict[type, tuple[str, ...]] = {
    Song: ("tags",),
    Songbook: ("entries",),
    SongVersion: (),
    SongbookEntry: (),
}

RecordKey = tuple[str, uuid.UUID]


def _is_modified(obj: object) -> bool:
    """True when a column or a synced relationship of a dirty object changed.

    `Session.dirty` also holds objects that were only touched, for example a
    song whose `songbook_entries` backref grew when an entry was added.
    """
    state = inspect(obj)
    keys = [attr.key for attr in state.mapper.column_attrs]
    keys += _SYNCED_RELATIONSHIPS[type(obj)]
    return any(state.attrs[key].history.has_changes() for key in keys)


def _records(obj: object) -> list[RecordKey]:
    """The synced records a change to `obj` belongs to."""
    if isinstance(obj, Song):
        return [("song", obj.id)]
    if isinstance(obj, Songbook):
        return [("songbook", obj.id)]
    if isinstance(obj, SongVersion):
        return [("song", obj.song_id)]
    if isinstance(obj, SongbookEntry):
        # An entry moved to another songbook changes both songbooks.
        history = inspect(obj).attrs.songbook_id.history
        ids = {obj.songbook_id, *history.deleted}
        return [("songbook", songbook_id) for songbook_id in ids]
    return []


def changed_records(session: Session) -> dict[RecordKey, bool]:
    """Map each record changed by the pending flush to whether it is deleted."""
    changes: dict[RecordKey, bool] = {}

    def mark(objects, deleted: bool, check_modified: bool = False) -> None:
        for obj in objects:
            if type(obj) not in _SYNCED_RELATIONSHIPS:
                continue
            if check_modified and not _is_modified(obj):
                continue
            own = isinstance(obj, (Song, Songbook))
            for key in _records(obj):
                if key[1] is None:
                    continue
                changes[key] = changes.get(key, False) or (deleted and own)

    mark(session.new, deleted=False)
    mark(session.dirty, deleted=False, check_modified=True)
    mark(session.deleted, deleted=True)
    return changes


@event.listens_for(Session, "after_flush")
def record_sync_changes(session: Session, flush_context: UOWTransaction) -> None:
    # After the flush every new row has its id, and Session.new/dirty/deleted
    # and attribute history still describe what the flush wrote.
    changes = changed_records(session)
    if not changes:
        return
    connection = session.connection()
    # Held until the transaction ends. Without it, a transaction that took a
    # lower seq could commit after a reader had moved past that seq, and its
    # change would never reach the client.
    connection.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": SYNC_LOCK_ID}
    )
    rows = [
        {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "seq": sync_changes_seq.next_value(),
            "deleted": deleted,
            "changed_at": func.now(),
        }
        for (entity_type, entity_id), deleted in sorted(
            changes.items(), key=lambda item: (item[0][0], str(item[0][1]))
        )
    ]
    statement = insert(SyncChange).values(rows)
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=[SyncChange.entity_type, SyncChange.entity_id],
            set_={
                "seq": statement.excluded.seq,
                "deleted": statement.excluded.deleted,
                "changed_at": statement.excluded.changed_at,
            },
        )
    )
