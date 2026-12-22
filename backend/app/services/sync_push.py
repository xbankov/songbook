"""Apply a client's offline changes to the library: the sync push.

See docs/sync-protocol.md, "Push". Each mutation is applied in its own
savepoint and gets its own result. The last write wins: a stale mutation is
still applied, and its result carries the server copy it replaced, so the
client can warn instead of losing that copy silently.

Every result is stored by the mutation's client id. A mutation sent again
gets its stored result back, marked as replayed, and is not applied twice.
"""

import uuid
from datetime import datetime, timezone

from app.models.song import Song
from app.models.sync import SyncChange, SyncMutation
from app.schemas.song import SongOut
from app.schemas.sync import (
    SyncErrorOut,
    SyncMutationIn,
    SyncMutationResult,
    SyncOverwritten,
    SyncPushIn,
    SyncPushOut,
    SyncSongData,
)
from app.services.sync_pull import check_cursor, current_epoch
from app.services.tags import resolve_tags
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload

# Arbitrary constant key for pg_advisory_xact_lock ("syncpush" in ASCII hex).
PUSH_LOCK_ID = 0x73796E6370757368

# Enough to find the problem without echoing a large, broken record back.
MAX_REPORTED_ERRORS = 5


class Rejected(Exception):
    """A mutation that cannot be applied; retrying it will not help."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


async def push_changes(db: AsyncSession, push: SyncPushIn) -> SyncPushOut:
    """Apply the mutations in order and answer one result for each.

    Raises `CursorReset` before anything is applied when the cursor is from
    another epoch.
    """
    has_cursor = bool(push.cursor)
    check_cursor(push.cursor, await current_epoch(db))
    # One push at a time, held to the end of the transaction. Two pushes of
    # the same mutation, such as a retry sent while the first push is still
    # running, would otherwise both find no stored result and both apply it.
    # It is taken before any other lock, so it cannot cause a deadlock.
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": PUSH_LOCK_ID})
    songs = await _lock_songs(db, [m.id for m in push.mutations if m.type == "song"])
    stored = await _stored_results(db, [m.mutation_id for m in push.mutations])
    results = []
    for mutation in push.mutations:
        result = stored.get(mutation.mutation_id)
        if result is None:
            result = await _apply(db, mutation, songs, has_cursor)
            # A repeat within the same push is a replay too.
            stored[mutation.mutation_id] = result
            results.append(result)
        else:
            results.append(result.model_copy(update={"replayed": True}))
    return SyncPushOut(results=results)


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
            received_at=datetime.now(timezone.utc),
            result=result.model_dump(mode="json", exclude={"replayed"}),
        )
    )
    await db.flush()


async def _lock_songs(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, Song]:
    """The pushed songs that exist, deleted ones included, locked for update.

    All rows are locked up front, in id order. The feed hook takes its
    advisory lock at the first flush and holds it to the end of the
    transaction; locking a row after that could wait on a REST request that
    holds the row and waits for the advisory lock, a deadlock.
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


async def _apply(
    db: AsyncSession,
    mutation: SyncMutationIn,
    songs: dict[uuid.UUID, Song],
    has_cursor: bool,
) -> SyncMutationResult:
    try:
        # A rejection raised inside rolls back whatever this mutation wrote.
        # The result is stored in the same savepoint, so the change and the
        # record that it was applied commit together or not at all.
        async with db.begin_nested():
            result = await _apply_song(db, mutation, songs, has_cursor)
            await _store_result(db, result)
            return result
    except Rejected as rejection:
        result = SyncMutationResult(
            mutation_id=mutation.mutation_id,
            status="rejected",
            error=SyncErrorOut(code=rejection.code, detail=rejection.detail),
        )
    # Stored too, so a replay is answered the same way even if the library
    # has changed since and the mutation would now apply.
    await _store_result(db, result)
    return result


def _base_seq(mutation: SyncMutationIn, has_cursor: bool) -> int:
    """The base_seq of an update or delete, checked against the push rules."""
    if mutation.base_seq is None:
        raise Rejected("invalid", f"An {mutation.op} needs the record's base_seq.")
    if not has_cursor:
        # base_seq counts from an epoch; without a cursor it cannot be checked.
        raise Rejected(
            "invalid",
            f"Pull before you push an {mutation.op}: a push without a cursor "
            "can only create records.",
        )
    return mutation.base_seq


def _song_data(mutation: SyncMutationIn) -> SyncSongData:
    if mutation.data is None:
        raise Rejected("invalid", f"A {mutation.op} needs the whole song in data.")
    try:
        return SyncSongData.model_validate(mutation.data)
    except ValidationError as error:
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or 'data'}: {item['msg']}"
            for item in error.errors()[:MAX_REPORTED_ERRORS]
        ]
        raise Rejected("invalid", "; ".join(problems)) from error


async def _current_seq(db: AsyncSession, song_id: uuid.UUID) -> int | None:
    return (
        await db.execute(
            select(SyncChange.seq).where(
                SyncChange.entity_type == "song", SyncChange.entity_id == song_id
            )
        )
    ).scalar_one_or_none()


async def _overwritten(
    db: AsyncSession, song: Song, base_seq: int
) -> SyncOverwritten | None:
    """The server copy a mutation replaces, when the client had not seen it."""
    if song.deleted_at is not None:
        return SyncOverwritten(deleted=True, data=None)
    seq = await _current_seq(db, song.id)
    if seq is not None and seq > base_seq:
        return SyncOverwritten(deleted=False, data=SongOut.model_validate(song))
    return None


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
        seq=await _current_seq(db, mutation.id) if exists else None,
        overwritten=overwritten,
    )


async def _apply_song(
    db: AsyncSession,
    mutation: SyncMutationIn,
    songs: dict[uuid.UUID, Song],
    has_cursor: bool,
) -> SyncMutationResult:
    song = songs.get(mutation.id)

    if mutation.op == "create":
        if mutation.base_seq is not None:
            raise Rejected("invalid", "A create must not have a base_seq.")
        data = _song_data(mutation)
        if song is not None:
            raise Rejected(
                "id_conflict",
                "A song with this id already exists. Create it again with a new id.",
            )
        song = Song(id=mutation.id, version=1)
        await _write_song(db, song, data)
        songs[song.id] = song
        return await _applied(db, mutation)

    base_seq = _base_seq(mutation, has_cursor)

    if mutation.op == "update":
        data = _song_data(mutation)
        if song is None:
            raise Rejected("not_found", "No song with this id exists on the server.")
        overwritten = await _overwritten(db, song, base_seq)
        song.version += 1
        await _write_song(db, song, data)
        return await _applied(db, mutation, overwritten=overwritten)

    if mutation.data is not None:
        raise Rejected("invalid", "A delete must not have data.")
    if song is None:
        # The client wants the song gone, and it is.
        return await _applied(db, mutation, exists=False)
    if song.deleted_at is not None:
        return await _applied(db, mutation)
    overwritten = await _overwritten(db, song, base_seq)
    song.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    return await _applied(db, mutation, overwritten=overwritten)
