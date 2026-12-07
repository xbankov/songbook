"""Database-backed check of the Guitar Pro collection import."""

import asyncio
import io
import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from app.api.song_import import import_guitar_pro
from app.migrate import upgrade_database
from app.models.song import Song, SongTab, SongVersion
from app.tests.guitar_pro_files import binary_tab, gp7_tab
from fastapi import Response
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from starlette.datastructures import UploadFile

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
needs_postgres = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


def _upload(name: str, data: bytes) -> UploadFile:
    return UploadFile(io.BytesIO(data), size=len(data), filename=name)


@needs_postgres
async def test_import_attaches_to_a_song_and_creates_another_in_postgres():
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    marker = uuid4().hex
    song_id = uuid4()
    riff = binary_tab(f"Riff {marker}", "Band")
    ballad = gp7_tab(f"Ballad {marker}", "Band")

    try:
        async with session_factory() as db:
            db.add(
                Song(
                    id=song_id,
                    title=f"Riff {marker}",
                    artist="Band",
                    capo=0,
                    key=None,
                    body="[G]la",
                    metadata_={},
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            await db.commit()

            result = await import_guitar_pro(
                Response(),
                files=[_upload("riff.gp5", riff), _upload("ballad.gp", ballad)],
                dry_run=False,
                selected=None,
                db=db,
            )
            await db.commit()

            assert result["skipped"] == []
            new_id = UUID(result["imported"][1]["song_id"])
            tabs = (
                await db.execute(
                    select(SongTab.song_id, SongTab.filename, SongTab.is_default)
                    .where(SongTab.song_id.in_([song_id, new_id]))
                    .order_by(SongTab.filename)
                )
            ).all()
            assert [tuple(t) for t in tabs] == [
                (new_id, "ballad.gp", True),
                (song_id, "riff.gp5", True),
            ]
            new_song = await db.get(Song, new_id)
            assert (new_song.title, new_song.body) == (f"Ballad {marker}", "")

            again = await import_guitar_pro(
                Response(),
                files=[_upload("riff.gp5", riff)],
                dry_run=True,
                selected=None,
                db=db,
            )
            assert again["entries"][0]["status"] == "duplicate"
    finally:
        async with session_factory() as db:
            ids = [song_id]
            ids += (
                (
                    await db.execute(
                        select(Song.id).where(Song.title == f"Ballad {marker}")
                    )
                )
                .scalars()
                .all()
            )
            await db.execute(delete(SongTab).where(SongTab.song_id.in_(ids)))
            await db.execute(delete(SongVersion).where(SongVersion.song_id.in_(ids)))
            await db.execute(delete(Song).where(Song.id.in_(ids)))
            await db.commit()
        await engine.dispose()
