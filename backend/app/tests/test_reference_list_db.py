"""Database-backed checks of a reference list preview: duplicates, catalog."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.song_import import preview_reference_list
from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.models.song import Song, SongSource
from app.services.catalog import lookup_keys

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
needs_postgres = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


def _song(title: str, artist: str, created_at: datetime, **kwargs) -> Song:
    return Song(
        id=uuid4(),
        title=title,
        artist=artist,
        capo=0,
        key=None,
        body="",
        metadata_={},
        version=1,
        created_at=created_at,
        updated_at=created_at,
        **kwargs,
    )


@needs_postgres
async def test_preview_marks_live_library_songs_and_their_urls_in_postgres():
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    marker = uuid4().hex
    older = _song(f"Song {marker}", "Band", now - timedelta(days=1))
    newer = _song(f"song {marker}", "band", now)
    deleted = _song(f"Gone {marker}", "Band", now, deleted_at=now)
    url = f"https://tabs.example.com/{marker}"
    gone_url = f"https://tabs.example.com/gone-{marker}"
    songs = [older, newer, deleted]

    try:
        async with session_factory() as db:
            db.add_all(songs)
            await db.flush()
            db.add_all(
                [
                    SongSource(song_id=newer.id, source_type="web", source_url=url),
                    SongSource(
                        song_id=deleted.id, source_type="web", source_url=gone_url
                    ),
                ]
            )
            await db.commit()

            result = await preview_reference_list(
                file=None,
                text=f"Band - Song {marker}\n{url}\nBand - Gone {marker}\n{gone_url}",
                db=db,
            )

            rows = result["rows"]
            assert [row["library_song_id"] for row in rows] == [
                older.id,
                newer.id,
                None,
                None,
            ]
            assert [row["duplicate"] for row in rows] == [True, True, False, False]
    finally:
        async with session_factory() as db:
            ids = [song.id for song in songs]
            await db.execute(delete(SongSource).where(SongSource.song_id.in_(ids)))
            await db.execute(delete(Song).where(Song.id.in_(ids)))
            await db.commit()
        await engine.dispose()


def _catalog_song(wikidata_id: str, title: str, artist: str, popularity: int):
    return CatalogSong(
        wikidata_id=wikidata_id,
        title=title,
        artist=artist,
        genres=[],
        popularity=popularity,
        **lookup_keys(title, artist),
    )


@needs_postgres
async def test_preview_matches_rows_to_the_catalog_in_postgres():
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    marker = uuid4().hex
    number = uuid4().int % 10**12
    known = _catalog_song(f"Q{number}1", f"Song {marker}", "Band; Guest", 50)
    obscure = _catalog_song(f"Q{number}2", f"Song {marker}", "Band", 1)
    other = _catalog_song(f"Q{number}3", f"Other {marker}", "Someone", 99)
    catalog = [known, obscure, other]

    try:
        async with session_factory() as db:
            db.add_all(catalog)
            await db.commit()

            result = await preview_reference_list(
                file=None,
                text=f"band - SONG {marker}!\nBand - Other {marker}",
                db=db,
            )

            rows = result["rows"]
            assert [row["status"] for row in rows] == ["matched", "needs_source"]
            assert rows[0]["catalog"]["wikidata_id"] == known.wikidata_id
    finally:
        async with session_factory() as db:
            ids = [song.wikidata_id for song in catalog]
            await db.execute(
                delete(CatalogSong).where(CatalogSong.wikidata_id.in_(ids))
            )
            await db.commit()
        await engine.dispose()
