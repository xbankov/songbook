"""Database-backed checks for the tab default rule (#182)."""

import asyncio
import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from app.api.tabs import set_default_tab
from app.migrate import upgrade_database
from app.models.song import Song, SongTab
from app.schemas.song import SongTabDefaultUpdate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
needs_postgres = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


@needs_postgres
async def test_set_default_clears_the_previous_default_in_postgres():
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    song_id = uuid4()
    first_id = uuid4()
    second_id = uuid4()

    try:
        async with session_factory() as db:
            song = Song(
                id=song_id,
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
            first = SongTab(
                id=first_id,
                song_id=song_id,
                filename="first.gp5",
                format="gp5",
                size=3,
                checksum="first",
                content=b"one",
                is_default=True,
                created_at=now,
            )
            second = SongTab(
                id=second_id,
                song_id=song_id,
                filename="second.gp5",
                format="gp5",
                size=3,
                checksum="second",
                content=b"two",
                is_default=False,
                created_at=now,
            )
            db.add_all([song, first, second])
            await db.commit()

            await set_default_tab(
                song_id,
                second_id,
                SongTabDefaultUpdate(is_default=True),
                db,
            )
            await db.commit()

            rows = await db.execute(select(SongTab).where(SongTab.song_id == song_id))
            by_id = {row.id: row for row in rows.scalars()}
            assert by_id[first_id].is_default is False
            assert by_id[second_id].is_default is True

            await db.delete(by_id[first_id])
            await db.delete(by_id[second_id])
            await db.delete(song)
            await db.commit()
    finally:
        await engine.dispose()
