"""Apply a client's offline changes to the library: the sync push.

See docs/sync-protocol.md, "Push". Each mutation is applied in its own
savepoint and gets its own result. The last write wins: a stale mutation is
still applied, and its result carries the server copy it replaced, so the
client can warn instead of losing that copy silently.

Every result is stored by the mutation's client id. A mutation sent again
gets its stored result back, marked as replayed, and is not applied twice.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange, SyncMutation
from app.schemas.song import SongOut
from app.schemas.sync import (
    SyncErrorOut,
    SyncMutationIn,
    SyncMutationResult,
    SyncOverwritten,
    SyncPushIn,
    SyncPushOut,
    SyncSongbook,
    SyncSongbookData,
    SyncSongData,
)
from app.services.spotify_links import find_links_for_new_songs
from app.services.sync_pull import check_cursor, current_epoch
from app.services.tags import resolve_tags
from pydantic import BaseModel, ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only, raiseload, selectinload

# Arbitrary constant key for pg_advisory_xact_lock ("syncpush" in ASCII hex).
PUSH_LOCK_ID = 0x73796E6370757368

# Enough to find the problem without echoing a large, broken record back.
MAX_REPORTED_ERRORS = 5


@dataclass
class _Records:
    """The pushed records that exist, deleted ones included, locked for update.

    Records created by the push are added as they are created.
    """

    has_cursor: bool
    songs: dict[uuid.UUID, Song] = field(default_factory=dict)
    songbooks: dict[uuid.UUID, Songbook] = field(default_factory=dict)
    # Songs that pushed entries name but the push does not change. Only their
    # id and deleted_at are loaded.
    entry_songs: dict[uuid.UUID, Song] = field(default_factory=dict)


class RejectedError(Exception):
    """A mutation that cannot be applied; retrying it will not help."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


async def push_changes(db: AsyncSession, push: SyncPushIn) -> SyncPushOut:
    """Apply the mutations in order and answer one result for each.

    Raises `CursorResetError` before anything is applied when the cursor is from
    another epoch.
    """
    has_cursor = bool(push.cursor)
    check_cursor(push.cursor, await current_epoch(db))
    # One push at a time, held to the end of the transaction. Two pushes of
    # the same mutation, such as a retry sent while the first push is still
    # running, would otherwise both find no stored result and both apply it.
    # It is taken before any other lock, so it cannot cause a deadlock.
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": PUSH_LOCK_ID})
    songs = await _lock_songs(db, _ids(push, "song"))
    records = _Records(
        has_cursor=has_cursor,
        songs=songs,
        entry_songs=await _lock_entry_songs(db, _entry_song_ids(push) - songs.keys()),
        songbooks=await _lock_songbooks(db, _ids(push, "songbook")),
    )
    stored = await _stored_results(db, [m.mutation_id for m in push.mutations])
    results = []
    created: list[uuid.UUID] = []
    for mutation in push.mutations:
        result = stored.get(mutation.mutation_id)
        if result is None:
            result = await _apply(db, mutation, records)
            # A repeat within the same push is a replay too.
            stored[mutation.mutation_id] = result
            results.append(result)
            if _created_song(mutation, result):
                created.append(mutation.id)
        else:
            results.append(result.model_copy(update={"replayed": True}))
    await _find_spotify_links(db, records, created)
    return SyncPushOut(results=results)


def _created_song(mutation: SyncMutationIn, result: SyncMutationResult) -> bool:
    return (
        mutation.type == "song"
        and mutation.op == "create"
        and result.status == "applied"
    )


async def _find_spotify_links(
    db: AsyncSession, records: _Records, created: list[uuid.UUID]
) -> None:
    """Look up the Spotify links of the songs this push created.

    It runs after every result is final, so each result's seq is that of the
    song as the client sent it. A link found here is written later in the
    transaction with a higher seq, and the client's next pull brings it. A
    song the same push deleted again is left alone.
    """
    songs = [records.songs[song_id] for song_id in created]
    await find_links_for_new_songs(
        db, [song for song in songs if song.deleted_at is None]
    )


def _ids(push: SyncPushIn, entity_type: str) -> list[uuid.UUID]:
    return [m.id for m in push.mutations if m.type == entity_type]


async def _stored_results(
    db: AsyncSession, mutation_ids: list[uuid.UUID]
) -> dict[uuid.UUID, SyncMutationResult]:
    if not mutation_ids:
        return {}
    rows = await db.execute(
        select(SyncMutation.mutation_id, SyncMutation.result).where(
            SyncMutation.mutation_id.in_(mutation_ids)
        )
    )
    return {
        mutation_id: SyncMutationResult.model_validate(result)
        for mutation_id, result in rows
    }


async def _store_result(db: AsyncSession, result: SyncMutationResult) -> None:
    db.add(
        SyncMutation(
            mutation_id=result.mutation_id,
            received_at=datetime.now(UTC),
            result=result.model_dump(mode="json", exclude={"replayed"}),
        )
    )
    await db.flush()


async def _lock_songs(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, Song]:
    """The pushed songs that exist, deleted ones included, locked for update.

    All rows are locked up front, in id order, songs before songbooks. The
    feed hook takes its advisory lock at the first flush and holds it to the
    end of the transaction; locking a row after that could wait on a REST
    request that holds the row and waits for the advisory lock, a deadlock.
    """
    if not ids:
        return {}
    result = await db.execute(
        select(Song)
        .where(Song.id.in_(ids))
        .order_by(Song.id)
        .options(raiseload(Song.versions), raiseload(Song.songbook_entries))
        .with_for_update()
    )
    return {song.id: song for song in result.scalars()}


def _entry_song_ids(push: SyncPushIn) -> set[uuid.UUID]:
    """The songs named by the entries of the pushed songbooks."""
    ids: set[uuid.UUID] = set()
    for mutation in push.mutations:
        if mutation.type != "songbook" or mutation.data is None:
            continue
        try:
            data = SyncSongbookData.model_validate(mutation.data)
        except ValidationError:
            # Nothing to lock: applying the mutation rejects it with the reason.
            continue
        ids.update(entry.song_id for entry in data.entries)
    return ids


async def _lock_entry_songs(
    db: AsyncSession, ids: set[uuid.UUID]
) -> dict[uuid.UUID, Song]:
    """The songs that pushed entries name, deleted ones included.

    Adding an entry makes Postgres take a key-share lock on its song, which
    waits for a REST request that is editing the song. The same lock is taken
    here, before the first flush, for the reason given in `_lock_songs`.
    """
    if not ids:
        return {}
    result = await db.execute(
        select(Song)
        .where(Song.id.in_(ids))
        .order_by(Song.id)
        # An entry only needs to know whether its song is deleted.
        .options(
            load_only(Song.id, Song.deleted_at),
            raiseload(Song.versions),
            raiseload(Song.songbook_entries),
            raiseload(Song.tags),
        )
        .with_for_update(read=True, key_share=True)
    )
    return {song.id: song for song in result.scalars()}


async def _lock_songbooks(
    db: AsyncSession, ids: list[uuid.UUID]
) -> dict[uuid.UUID, Songbook]:
    """The pushed songbooks that exist, with their entries, locked for update.

    Entries are locked too: a push replaces them, and a REST request may
    change one after it has taken the feed lock. See `_lock_songs` for why
    every row is locked before the first flush.
    """
    if not ids:
        return {}
    # Entries only need their song's deleted_at to tell if they are hidden.
    entry_song = selectinload(Songbook.entries).selectinload(SongbookEntry.song)
    result = await db.execute(
        select(Songbook)
        .where(Songbook.id.in_(ids))
        .order_by(Songbook.id)
        .options(
            entry_song.load_only(Song.id, Song.deleted_at),
            entry_song.raiseload(Song.versions),
            entry_song.raiseload(Song.songbook_entries),
            entry_song.raiseload(Song.tags),
        )
        .with_for_update()
    )
    songbooks = {songbook.id: songbook for songbook in result.scalars()}
    await db.execute(
        select(SongbookEntry.id)
        .where(SongbookEntry.songbook_id.in_(ids))
        .order_by(SongbookEntry.id)
        .with_for_update()
    )
    return songbooks


async def _apply(
    db: AsyncSession, mutation: SyncMutationIn, records: _Records
) -> SyncMutationResult:
    apply = _apply_song if mutation.type == "song" else _apply_songbook
    try:
        # A rejection raised inside rolls back whatever this mutation wrote.
        # The result is stored in the same savepoint, so the change and the
        # record that it was applied commit together or not at all.
        async with db.begin_nested():
            result = await apply(db, mutation, records)
            await _store_result(db, result)
            return result
    except RejectedError as rejection:
        result = SyncMutationResult(
            mutation_id=mutation.mutation_id,
            status="rejected",
            error=SyncErrorOut(code=rejection.code, detail=rejection.detail),
        )
    # Stored too, so a replay is answered the same way even if the library
    # has changed since and the mutation would now apply.
    await _store_result(db, result)
    return result


def _base_seq(mutation: SyncMutationIn, *, has_cursor: bool) -> int:
    """The base_seq of an update or delete, checked against the push rules."""
    if mutation.base_seq is None:
        raise RejectedError("invalid", f"An {mutation.op} needs the record's base_seq.")
    if not has_cursor:
        # base_seq counts from an epoch; without a cursor it cannot be checked.
        raise RejectedError(
            "invalid",
            f"Pull before you push an {mutation.op}: a push without a cursor "
            "can only create records.",
        )
    return mutation.base_seq


def _data[Data: BaseModel](mutation: SyncMutationIn, model: type[Data]) -> Data:
    if mutation.data is None:
        raise RejectedError(
            "invalid", f"A {mutation.op} needs the whole {mutation.type} in data."
        )
    try:
        return model.model_validate(mutation.data)
    except ValidationError as error:
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or 'data'}: {item['msg']}"
            for item in error.errors()[:MAX_REPORTED_ERRORS]
        ]
        raise RejectedError("invalid", "; ".join(problems)) from error


async def _current_seq(
    db: AsyncSession, entity_type: str, entity_id: uuid.UUID
) -> int | None:
    return (
        await db.execute(
            select(SyncChange.seq).where(
                SyncChange.entity_type == entity_type,
                SyncChange.entity_id == entity_id,
            )
        )
    ).scalar_one_or_none()


async def _overwritten(
    db: AsyncSession, mutation: SyncMutationIn, record: Song | Songbook, base_seq: int
) -> SyncOverwritten | None:
    """The server copy a mutation replaces, when the client had not seen it."""
    if record.deleted_at is not None:
        return SyncOverwritten(deleted=True, data=None)
    seq = await _current_seq(db, mutation.type, record.id)
    if seq is None or seq <= base_seq:
        return None
    data = (
        SongOut.model_validate(record)
        if isinstance(record, Song)
        else SyncSongbook.model_validate(record)
    )
    return SyncOverwritten(deleted=False, data=data)


async def _write_song(db: AsyncSession, song: Song, data: SyncSongData) -> None:
    # Resolved first: its queries flush the session, and a new song must not
    # be flushed before its columns and tags are set.
    tags = await resolve_tags(db, data.tags)
    song.title = data.title
    song.artist = data.artist
    song.capo = data.capo
    song.key = data.key
    song.body = data.body
    song.metadata_ = data.metadata
    song.tags = tags
    # A change to a deleted song brings it back.
    song.deleted_at = None
    db.add(song)
    db.add(song.current_version())
    await db.flush()


async def _applied(
    db: AsyncSession,
    mutation: SyncMutationIn,
    *,
    exists: bool = True,
    overwritten: SyncOverwritten | None = None,
) -> SyncMutationResult:
    return SyncMutationResult(
        mutation_id=mutation.mutation_id,
        status="applied",
        seq=await _current_seq(db, mutation.type, mutation.id) if exists else None,
        overwritten=overwritten,
    )


def _check_create(mutation: SyncMutationIn, record: Song | Songbook | None) -> None:
    if mutation.base_seq is not None:
        raise RejectedError("invalid", "A create must not have a base_seq.")
    if record is not None:
        raise RejectedError(
            "id_conflict",
            f"A {mutation.type} with this id already exists. "
            "Create it again with a new id.",
        )


def _check_update(mutation: SyncMutationIn, record: Song | Songbook | None) -> None:
    if record is None:
        raise RejectedError(
            "not_found", f"No {mutation.type} with this id exists on the server."
        )


async def _delete(
    db: AsyncSession,
    mutation: SyncMutationIn,
    record: Song | Songbook | None,
    base_seq: int,
) -> SyncMutationResult:
    if mutation.data is not None:
        raise RejectedError("invalid", "A delete must not have data.")
    if record is None:
        # The client wants the record gone, and it is.
        return await _applied(db, mutation, exists=False)
    if record.deleted_at is not None:
        return await _applied(db, mutation)
    overwritten = await _overwritten(db, mutation, record, base_seq)
    record.deleted_at = datetime.now(UTC)
    await db.flush()
    return await _applied(db, mutation, overwritten=overwritten)


async def _apply_song(
    db: AsyncSession, mutation: SyncMutationIn, records: _Records
) -> SyncMutationResult:
    song = records.songs.get(mutation.id)

    if mutation.op == "create":
        data = _data(mutation, SyncSongData)
        _check_create(mutation, song)
        song = Song(id=mutation.id, version=1)
        await _write_song(db, song, data)
        records.songs[song.id] = song
        return await _applied(db, mutation)

    base_seq = _base_seq(mutation, has_cursor=records.has_cursor)
    if mutation.op == "delete":
        return await _delete(db, mutation, song, base_seq)

    data = _data(mutation, SyncSongData)
    _check_update(mutation, song)
    overwritten = await _overwritten(db, mutation, song, base_seq)
    song.version += 1
    await _write_song(db, song, data)
    return await _applied(db, mutation, overwritten=overwritten)


def _entry_songs(data: SyncSongbookData, records: _Records) -> dict[uuid.UUID, Song]:
    """The songs the entries name, deleted ones included.

    A deleted song is a valid entry that stays hidden.
    """
    ids = {entry.song_id for entry in data.entries}
    known = records.entry_songs | records.songs
    unknown = sorted(ids - known.keys(), key=str)
    if unknown:
        raise RejectedError(
            "unknown_song",
            f"No song with id {unknown[0]} exists on the server. Push the "
            "song first, or remove it from the songbook.",
        )
    return {song_id: known[song_id] for song_id in ids}


async def _check_entry_ids(
    db: AsyncSession, data: SyncSongbookData, songbook_id: uuid.UUID
) -> None:
    """Entry ids are global, so a pushed entry must not belong to another book."""
    ids = [entry.id for entry in data.entries]
    if not ids:
        return
    taken = (
        await db.execute(
            select(SongbookEntry.id)
            .where(SongbookEntry.id.in_(ids), SongbookEntry.songbook_id != songbook_id)
            .order_by(SongbookEntry.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if taken is not None:
        raise RejectedError(
            "id_conflict",
            f"Entry {taken} belongs to another songbook. "
            "Add it again with a new id.",
        )


async def _write_songbook(
    db: AsyncSession, songbook: Songbook, data: SyncSongbookData, records: _Records
) -> None:
    songs = _entry_songs(data, records)
    await _check_entry_ids(db, data, songbook.id)
    songbook.name = data.name
    songbook.subtitle = data.subtitle
    songbook.description = data.description
    songbook.author = data.author
    songbook.date = data.date
    songbook.genre = data.genre
    songbook.difficulty = data.difficulty
    songbook.chord_diagrams = data.chord_diagrams
    # Only the values that were set, as the REST API stores them, so the
    # others keep following the global settings.
    settings = data.print_settings
    songbook.print_settings = (
        settings.model_dump(exclude_none=True) if settings else None
    ) or None
    stored = {entry.id: entry for entry in songbook.entries}
    entries = []
    for item in data.entries:
        entry = stored.get(item.id) or SongbookEntry(id=item.id)
        # The object, not only the id, so the entry can tell at once whether
        # it is hidden, for a later mutation of the same songbook.
        entry.song = songs[item.song_id]
        entry.transpose = item.transpose
        entry.double_column = item.double_column
        entry.capo = item.capo
        entries.append(entry)
    ordered = songbook.with_hidden_entries(entries)
    for index, entry in enumerate(ordered):
        entry.sort_order = index
    # Stored entries left out of the list are deleted with it.
    songbook.entries = ordered
    # A change to a deleted songbook brings it back.
    songbook.deleted_at = None
    songbook.updated_at = datetime.now(UTC)
    db.add(songbook)
    await db.flush()


async def _apply_songbook(
    db: AsyncSession, mutation: SyncMutationIn, records: _Records
) -> SyncMutationResult:
    songbook = records.songbooks.get(mutation.id)

    if mutation.op == "create":
        data = _data(mutation, SyncSongbookData)
        _check_create(mutation, songbook)
        # Every column is set, so none is left to load after the insert.
        songbook = Songbook(id=mutation.id, cover_image_type=None, entries=[])
        await _write_songbook(db, songbook, data, records)
        records.songbooks[songbook.id] = songbook
        return await _applied(db, mutation)

    base_seq = _base_seq(mutation, has_cursor=records.has_cursor)
    if mutation.op == "delete":
        return await _delete(db, mutation, songbook, base_seq)

    data = _data(mutation, SyncSongbookData)
    _check_update(mutation, songbook)
    overwritten = await _overwritten(db, mutation, songbook, base_seq)
    await _write_songbook(db, songbook, data, records)
    return await _applied(db, mutation, overwritten=overwritten)
