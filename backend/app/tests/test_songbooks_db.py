"""Database-backed checks for the songbook routes."""

import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.songbooks import reorder_songbook
from app.migrate import upgrade_database
from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.schemas.songbook import SongbookDetailOut, SongbookOrderUpdate

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


async def test_reorder_answers_with_every_entry_and_its_song():
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    songs = [
        Song(id=uuid4(), title=f"Song {index}", body="", metadata_={})
        for index in range(3)
    ]
    book = Songbook(id=uuid4(), name="Book")
    entries = [
        SongbookEntry(
            id=uuid4(), songbook_id=book.id, song_id=song.id, sort_order=index
        )
        for index, song in enumerate(songs)
    ]
    reversed_ids = [entry.id for entry in reversed(entries)]

    try:
        async with session_factory() as db:
            db.add_all([*songs, book])
            await db.flush()
            db.add_all(entries)
            await db.commit()

        async with session_factory() as db:
            reordered = await reorder_songbook(
                book.id, SongbookOrderUpdate(entry_ids=reversed_ids), db
            )
            # The response is built outside the session's await context, so
            # nothing may be left to load.
            response = SongbookDetailOut.model_validate(reordered)
    finally:
        await engine.dispose()

    assert [entry.id for entry in response.entries] == reversed_ids
    assert [entry.song.title for entry in response.entries] == [
        "Song 2",
        "Song 1",
        "Song 0",
    ]
