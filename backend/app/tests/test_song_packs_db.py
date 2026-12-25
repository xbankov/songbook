"""Database-backed check for the song pack import (#253).

The other pack tests use a fake session, so this one writes to Postgres to
catch column lengths, the tag link and the JSON metadata on the real models.
"""

import asyncio
import io
import os
import zipfile
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.migrate import upgrade_database
from app.models.song import Song, SongSource, SongVersion
from app.models.tag import Tag, song_tags
from app.services.song_packs import PackDefinition, import_pack, preview_pack

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
needs_postgres = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


@needs_postgres
async def test_a_pack_import_writes_songs_tags_and_sources_to_postgres(tmp_path):
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    archive = tmp_path / "pack.zip"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zip_file:
        zip_file.writestr(
            "pack/píseň.cho", "{title: Píseň}\n{artist: Kapela}\n[G]La [C]la"
        )
    archive.write_bytes(buffer.getvalue())
    # A unique name, so the pack's tag does not meet one from an earlier run.
    pack = PackDefinition(
        id="db-test-pack",
        name=f"DB test pack {uuid4()}",
        url="https://example.org/pack.zip",
        format="zip",
        parser="batch",
        licence="Synthetic songs written for the tests.",
        size_bytes=len(buffer.getvalue()),
    )
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    try:
        async with session_factory() as db:
            entries = await preview_pack(db, archive)
            result = await import_pack(db, pack, entries, {0})

            [song] = result.imported
            stored = await db.scalar(select(Song).where(Song.id == song.id))
            assert stored.metadata_ == {
                "imported_from": "https://example.org/pack.zip#p%C3%ADse%C5%88.cho",
                "song_pack": "db-test-pack",
            }
            tag_names = await db.scalars(
                select(Tag.name)
                .join(song_tags, song_tags.c.tag_id == Tag.id)
                .where(song_tags.c.song_id == song.id)
            )
            assert tag_names.all() == [pack.name]
            source = await db.scalar(
                select(SongSource).where(SongSource.song_id == song.id)
            )
            assert source.source_type == "song-pack"
            version = await db.scalar(
                select(SongVersion).where(SongVersion.song_id == song.id)
            )
            assert version.title == "Píseň"
            # The rows reached Postgres through the flushes; nothing is kept.
            await db.rollback()
    finally:
        await engine.dispose()
