"""Database-backed checks for the sync change feed and epoch (#71)."""

import asyncio
import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from app.api.songbooks import add_song_to_songbook, delete_songbook
from app.api.songs import update_song
from app.migrate import upgrade_database
from app.models.song import Song, SongVersion
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange, SyncState
from app.models.tag import Tag
from app.schemas.song import SongUpdate
from app.sync_epoch import rotate_epoch
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


@pytest.fixture
async def session_factory():
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


def _song(**fields) -> Song:
    now = datetime.now(timezone.utc)
    values = dict(
        id=uuid4(),
        title="Song",
        artist="Artist",
        capo=0,
        key=None,
        body="[G]la",
        metadata_={},
        version=1,
        created_at=now,
        updated_at=now,
    )
    values.update(fields)
    return Song(**values)


def _songbook() -> Songbook:
    now = datetime.now(timezone.utc)
    return Songbook(
        id=uuid4(), name="Book", description="", created_at=now, updated_at=now
    )


async def _change(db: AsyncSession, entity_type: str, entity_id: UUID):
    result = await db.execute(
        select(SyncChange).where(
            SyncChange.entity_type == entity_type, SyncChange.entity_id == entity_id
        )
    )
    return result.scalar_one_or_none()


async def _seq(factory, entity_type: str, entity_id: UUID) -> int | None:
    async with factory() as db:
        change = await _change(db, entity_type, entity_id)
        return None if change is None else change.seq


async def test_song_create_edit_and_delete_move_its_feed_row(session_factory):
    song = _song()
    async with session_factory() as db:
        db.add(song)
        await db.commit()
    created = await _seq(session_factory, "song", song.id)
    assert created is not None

    async with session_factory() as db:
        loaded = await db.get(Song, song.id)
        loaded.title = "Renamed"
        await db.commit()
    edited = await _seq(session_factory, "song", song.id)
    assert edited > created

    async with session_factory() as db:
        await db.delete(await db.get(Song, song.id))
        await db.commit()
    async with session_factory() as db:
        change = await _change(db, "song", song.id)
    # The row stays, so clients holding an older cursor learn of the delete.
    assert change.deleted is True
    assert change.seq > edited


async def test_tag_and_version_changes_count_as_song_changes(session_factory):
    song = _song()
    async with session_factory() as db:
        db.add(song)
        await db.commit()
    before = await _seq(session_factory, "song", song.id)

    async with session_factory() as db:
        loaded = await db.get(Song, song.id)
        loaded.tags = [Tag(name=f"tag-{uuid4()}")]
        await db.commit()
    tagged = await _seq(session_factory, "song", song.id)
    assert tagged > before

    async with session_factory() as db:
        db.add(
            SongVersion(
                song_id=song.id,
                version=2,
                title="Song",
                artist="Artist",
                body="[G]la",
            )
        )
        await db.commit()
    assert await _seq(session_factory, "song", song.id) > tagged


async def test_entry_changes_move_the_songbook_but_not_the_song(session_factory):
    song = _song()
    book = _songbook()
    async with session_factory() as db:
        db.add_all([song, book])
        await db.commit()
    song_seq = await _seq(session_factory, "song", song.id)
    book_seq = await _seq(session_factory, "songbook", book.id)

    async with session_factory() as db:
        entry = await add_song_to_songbook(book.id, song.id, None, db)
        await db.commit()
    added = await _seq(session_factory, "songbook", book.id)
    assert added > book_seq
    # The entry is not part of the synced song, so the song keeps its seq.
    assert await _seq(session_factory, "song", song.id) == song_seq

    async with session_factory() as db:
        loaded = await db.get(SongbookEntry, entry.id)
        loaded.transpose = 2
        await db.commit()
    edited = await _seq(session_factory, "songbook", book.id)
    assert edited > added

    async with session_factory() as db:
        await db.delete(await db.get(SongbookEntry, entry.id))
        await db.commit()
    assert await _seq(session_factory, "songbook", book.id) > edited
    assert await _seq(session_factory, "song", song.id) == song_seq


async def test_deleting_a_song_changes_the_songbooks_that_held_it(session_factory):
    song = _song()
    book = _songbook()
    async with session_factory() as db:
        db.add_all([song, book])
        await db.flush()
        db.add(SongbookEntry(songbook_id=book.id, song_id=song.id))
        await db.commit()
    book_seq = await _seq(session_factory, "songbook", book.id)

    async with session_factory() as db:
        await db.delete(await db.get(Song, song.id))
        await db.commit()

    async with session_factory() as db:
        book_change = await _change(db, "songbook", book.id)
    assert book_change.seq > book_seq
    assert book_change.deleted is False


async def test_soft_delete_and_restore_reach_the_feed(session_factory):
    song = _song()
    book = _songbook()
    async with session_factory() as db:
        db.add_all([song, book])
        await db.flush()
        db.add(SongbookEntry(songbook_id=book.id, song_id=song.id))
        await db.commit()
    book_seq = await _seq(session_factory, "songbook", book.id)

    for deleted_at in (datetime.now(timezone.utc), None):
        async with session_factory() as db:
            (await db.get(Song, song.id)).deleted_at = deleted_at
            await db.commit()
        async with session_factory() as db:
            song_change = await _change(db, "song", song.id)
            book_change = await _change(db, "songbook", book.id)
            entries = await db.execute(
                select(SongbookEntry).where(SongbookEntry.songbook_id == book.id)
            )
            assert len(entries.scalars().all()) == 1
        assert song_change.deleted is (deleted_at is not None)
        # The visible entries changed, so clients need the songbook again.
        assert book_change.seq > book_seq
        assert book_change.deleted is False
        book_seq = book_change.seq


async def test_changes_below_a_deleted_record_keep_it_deleted(session_factory):
    song = _song()
    book = _songbook()
    now = datetime.now(timezone.utc)
    async with session_factory() as db:
        db.add_all([song, book])
        await db.flush()
        song.deleted_at = now
        book.deleted_at = now
        await db.commit()
    song_seq = await _seq(session_factory, "song", song.id)

    async with session_factory() as db:
        db.add_all(
            [
                SongVersion(
                    song_id=song.id, version=2, title="Song", artist="A", body=""
                ),
                SongbookEntry(songbook_id=book.id, song_id=song.id),
            ]
        )
        await db.commit()

    async with session_factory() as db:
        song_change = await _change(db, "song", song.id)
        book_change = await _change(db, "songbook", book.id)
    assert song_change.seq > song_seq
    assert song_change.deleted is True
    assert book_change.deleted is True


async def test_rest_changes_reach_the_feed(session_factory):
    song = _song()
    book = _songbook()
    async with session_factory() as db:
        db.add_all([song, book])
        await db.commit()
    song_seq = await _seq(session_factory, "song", song.id)

    async with session_factory() as db:
        loaded = await db.get(Song, song.id, with_for_update=True)
        await update_song(SongUpdate(title="From the web app"), loaded, db)
        await db.commit()
    assert await _seq(session_factory, "song", song.id) > song_seq

    async with session_factory() as db:
        await delete_songbook(book.id, db)
        await db.commit()
    async with session_factory() as db:
        assert (await _change(db, "songbook", book.id)).deleted is True


async def test_a_rolled_back_change_leaves_the_feed_alone(session_factory):
    song = _song()
    async with session_factory() as db:
        db.add(song)
        await db.flush()
        await db.rollback()
    assert await _seq(session_factory, "song", song.id) is None


async def test_writers_wait_for_each_other_so_seq_follows_commit_order(
    session_factory,
):
    first = _song()
    second = _song()
    async with session_factory() as first_db, session_factory() as second_db:
        first_db.add(first)
        await first_db.flush()

        # The first transaction holds the feed lock until it commits, so the
        # second cannot take a seq before then.
        second_db.add(second)
        waiting = asyncio.create_task(second_db.flush())
        await asyncio.sleep(0.5)
        assert not waiting.done()

        await first_db.commit()
        await asyncio.wait_for(waiting, timeout=5)
        await second_db.commit()

    first_seq = await _seq(session_factory, "song", first.id)
    second_seq = await _seq(session_factory, "song", second.id)
    assert first_seq < second_seq


async def test_rotate_epoch_writes_a_new_epoch(session_factory):
    async with session_factory() as db:
        before = (await db.execute(select(SyncState.epoch))).scalar_one()

    epoch = await rotate_epoch(DATABASE_URL)

    async with session_factory() as db:
        rows = (await db.execute(select(SyncState.epoch))).scalars().all()
    assert rows == [epoch]
    assert epoch != before


async def test_rotate_epoch_creates_a_missing_row(session_factory):
    async with session_factory() as db:
        await db.execute(delete(SyncState))
        await db.commit()

    epoch = await rotate_epoch(DATABASE_URL)

    async with session_factory() as db:
        assert (await db.execute(select(SyncState.epoch))).scalars().all() == [epoch]
