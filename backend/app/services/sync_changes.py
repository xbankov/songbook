"""Record every song and songbook change in the sync feed (`sync_changes`).

The hook runs on every ORM flush, so the REST API, imports, song packs and
future endpoints all feed the same table without calling anything. Changes
to a song's tags or versions, and to a songbook's entries, count as changes
to the song or songbook, because sync sends each record whole. Deleting or
restoring a song also changes the songbooks that hold it, because their
entries for a deleted song are hidden.

Bulk `update()`/`delete()` statements bypass the flush and are not recorded;
change songs and songbooks through ORM objects.
"""

import uuid

from sqlalchemy import Connection, event, func, inspect, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, UOWTransaction

from app.models.song import Song, SongVersion
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange, sync_changes_seq

# Arbitrary constant key for pg_advisory_xact_lock ("syncfeed" in ASCII hex).
SYNC_LOCK_ID = 0x73796E6366656564

# Relationships whose changes alter the synced record, besides its columns.
_SYNCED_RELATIONSHIPS: dict[type, tuple[str, ...]] = {
    Song: ("tags",),
    Songbook: ("entries",),
    SongVersion: (),
    SongbookEntry: (),
}

_MODELS: dict[str, type[Song] | type[Songbook]] = {"song": Song, "songbook": Songbook}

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


def changed_records(session: Session) -> set[RecordKey]:
    """The records whose own rows or child rows the flush wrote."""
    modified = [
        obj
        for obj in session.dirty
        if type(obj) in _SYNCED_RELATIONSHIPS and _is_modified(obj)
    ]
    written = (*session.new, *modified, *session.deleted)
    return {key for obj in written for key in _records(obj) if key[1] is not None}


def _songbooks_with_changed_visibility(
    session: Session, connection: Connection
) -> set[RecordKey]:
    """Live songbooks holding a song that the flush deleted or restored."""
    song_ids = [
        obj.id
        for obj in session.dirty
        if isinstance(obj, Song) and inspect(obj).attrs.deleted_at.history.has_changes()
    ]
    if not song_ids:
        return set()
    songbook_ids = connection.execute(
        select(SongbookEntry.songbook_id)
        .join(Songbook, Songbook.id == SongbookEntry.songbook_id)
        .where(SongbookEntry.song_id.in_(song_ids), Songbook.deleted_at.is_(None))
    ).scalars()
    return {("songbook", songbook_id) for songbook_id in songbook_ids}


def _live_records(connection: Connection, records: set[RecordKey]) -> set[RecordKey]:
    """The given records that exist and are not deleted."""
    live: set[RecordKey] = set()
    for entity_type, model in _MODELS.items():
        ids = [entity_id for kind, entity_id in records if kind == entity_type]
        if ids:
            found = connection.execute(
                select(model.id).where(model.id.in_(ids), model.deleted_at.is_(None))
            ).scalars()
            live.update((entity_type, entity_id) for entity_id in found)
    return live


@event.listens_for(Session, "after_flush")
def record_sync_changes(session: Session, _flush_context: UOWTransaction) -> None:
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
    changes |= _songbooks_with_changed_visibility(session, connection)
    # Read from the database, because a change to a tag, version or entry does
    # not tell whether its song or songbook is deleted.
    live = _live_records(connection, changes)
    rows = [
        {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "seq": sync_changes_seq.next_value(),
            "deleted": (entity_type, entity_id) not in live,
            "changed_at": func.now(),
        }
        for entity_type, entity_id in sorted(
            changes, key=lambda key: (key[0], str(key[1]))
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
