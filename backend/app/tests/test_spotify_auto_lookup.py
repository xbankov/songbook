"""Finding Spotify links for new and imported songs (#346)."""

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.database import get_db
from app.main import app
from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.models.settings import Settings
from app.models.song import Song
from app.services.catalog import import_catalog
from app.services.listening_links import MAX_LINKS
from app.services.settings import SETTINGS_ID
from app.services.spotify_links import find_links_enabled, find_links_for_new_songs
from app.tests.test_auth import auth_header
from app.tests.test_catalog import DATABASE_URL, EMPTY_ROW, _write, needs_postgres
from app.tests.test_spotify_links import OTHER, SPOTIFY, TRACK, _track

pytestmark = pytest.mark.spotify_lookup

FAILURE = OperationalError("SELECT", {}, Exception("canceling statement"))


class _Rows:
    def all(self):
        return []


class _Session:
    """Answers the setting, then each catalog query with the next list.

    An answer that is an exception is raised instead, as a failed query is.
    """

    def __init__(self, *, enabled=True, answers=(), flush_error=None):
        self.enabled = enabled
        self.flush_error = flush_error
        self.answers = list(answers)
        self.queries = 0
        self.savepoints = 0
        self.added: list = []

    @contextlib.asynccontextmanager
    async def begin_nested(self):
        self.savepoints += 1
        yield

    async def execute(self, statement):
        # The import's duplicate check: the library is empty.
        return _Rows()

    async def scalar(self, statement):
        if isinstance(self.enabled, Exception):
            raise self.enabled
        return self.enabled

    async def scalars(self, statement):
        self.queries += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return iter(answer)

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        if self.flush_error is not None:
            raise self.flush_error
        now = datetime.now(UTC)
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = uuid4()
            if isinstance(obj, Song):
                obj.version = obj.version or 1
                obj.metadata_ = obj.metadata_ or {}
                obj.created_at = obj.created_at or now
                obj.updated_at = obj.updated_at or now
                obj.tags = []

    async def refresh(self, obj):
        pass


def _song(title="Dancing Queen", artist="ABBA", metadata=None) -> Song:
    return Song(id=uuid4(), title=title, artist=artist, metadata_=metadata)


async def test_a_certain_match_is_attached_to_a_new_song():
    song = _song(metadata=None)
    db = _Session(answers=[[_track("Q1", TRACK)]])

    await find_links_for_new_songs(db, [song])

    [link] = song.metadata_["listening_links"]
    assert link["url"] == SPOTIFY
    assert link["found"]["source"] == "catalog"
    assert link["found"]["confidence"] == "high"


async def test_unsure_results_are_not_attached():
    song = _song(metadata={})
    db = _Session(answers=[[_track("Q1", TRACK), _track("Q2", OTHER)], []])

    await find_links_for_new_songs(db, [song])

    assert song.metadata_ == {}


async def test_a_spotify_link_the_song_has_is_kept_without_a_query():
    stored = [{"service": "spotify", "url": f"https://open.spotify.com/track/{OTHER}"}]
    song = _song(metadata={"listening_links": stored})
    db = _Session()

    await find_links_for_new_songs(db, [song])

    assert song.metadata_ == {"listening_links": stored}
    assert (db.queries, db.savepoints) == (0, 0)


async def test_the_setting_turns_the_lookup_off():
    song = _song(metadata={})
    db = _Session(enabled=False, answers=[[_track("Q1", TRACK)]])

    await find_links_for_new_songs(db, [song])

    assert song.metadata_ == {}
    assert db.queries == 0


async def test_a_failed_write_of_the_new_song_is_not_caught_as_a_lookup_error(
    caplog,
):
    db = _Session(flush_error=FAILURE, answers=[[_track("Q1", TRACK)]])

    with caplog.at_level(logging.ERROR), pytest.raises(OperationalError):
        await find_links_for_new_songs(db, [_song(metadata={})])

    assert (db.queries, db.savepoints) == (0, 0)
    assert caplog.records == []


async def test_without_a_settings_row_the_lookup_is_on():
    assert await find_links_enabled(_Session(enabled=None)) is True


async def test_a_failed_setting_read_skips_the_lookup(caplog):
    song = _song(metadata={})
    db = _Session(enabled=FAILURE, answers=[[_track("Q1", TRACK)]])

    with caplog.at_level(logging.ERROR):
        await find_links_for_new_songs(db, [song])

    assert song.metadata_ == {}
    assert db.queries == 0
    assert "Could not read the Spotify lookup setting" in caplog.text


async def test_a_failed_lookup_saves_the_songs_without_a_link(caplog):
    first, second = _song(metadata={}), _song("Waterloo", metadata={})
    db = _Session(answers=[[_track("Q1", TRACK)], FAILURE])

    with caplog.at_level(logging.ERROR):
        await find_links_for_new_songs(db, [first, second])

    # The lookups share a savepoint, so a failure leaves the import's
    # transaction usable, and no song gets half a result.
    assert first.metadata_ == {}
    assert second.metadata_ == {}
    assert db.savepoints == 2
    assert "2 new songs were saved without a link" in caplog.text


async def test_a_song_without_room_for_a_link_is_skipped():
    stored = [
        {"service": "link", "url": f"https://a.org/{n}"} for n in range(MAX_LINKS)
    ]
    full, other = _song(metadata={"listening_links": stored}), _song(metadata={})
    db = _Session(answers=[[_track("Q1", TRACK)], [_track("Q1", TRACK)]])

    await find_links_for_new_songs(db, [full, other])

    assert full.metadata_ == {"listening_links": stored}
    assert other.metadata_["listening_links"][0]["url"] == SPOTIFY


def _post(db: _Session, path: str, **kwargs):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        return TestClient(app).post(path, headers=auth_header(), **kwargs)
    finally:
        app.dependency_overrides.clear()


def test_a_created_song_gets_its_spotify_link():
    db = _Session(answers=[[_track("Q1", TRACK)]])

    response = _post(
        db, "/api/songs", json={"title": "Dancing Queen", "artist": "ABBA", "body": ""}
    )

    assert response.status_code == 201
    [link] = response.json()["metadata"]["listening_links"]
    assert link["url"] == SPOTIFY
    # Finding the link does not count as an edit of the new song.
    assert response.json()["version"] == 1


def test_imported_files_get_their_links_and_a_failure_keeps_the_import():
    files = [
        (
            "files",
            (
                "queen.cho",
                b"{title: Dancing Queen}\n{artist: ABBA}\n[A]You can dance\n",
                "text/plain",
            ),
        ),
        (
            "files",
            (
                "other.cho",
                b"{title: Waterloo}\n{artist: ABBA}\n[A]You can dance\n",
                "text/plain",
            ),
        ),
    ]
    found = _Session(answers=[[_track("Q1", TRACK)], [], []])
    failed = _Session(answers=[FAILURE])

    ok = _post(found, "/api/songs/import/files?dry_run=false", files=files)
    kept = _post(failed, "/api/songs/import/files?dry_run=false", files=files)

    assert ok.status_code == 201
    queen, waterloo = ok.json()["imported"]
    assert queen["metadata"]["listening_links"][0]["url"] == SPOTIFY
    assert "listening_links" not in waterloo["metadata"]
    assert kept.status_code == 201
    assert len(kept.json()["imported"]) == 2


@needs_postgres
async def test_new_songs_get_links_from_the_imported_catalog(tmp_path):
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    queen = EMPTY_ROW | {"title": "Dancing Queen", "artist": "ABBA"}
    rows = [queen | {"wikidata_id": "Q1", "spotify_track_id": TRACK}]
    found = Song(title="Dancing Queen", artist="Abba", body="", capo=0)
    off = Song(title="Dancing Queen", artist="Abba", body="", capo=0)
    try:
        async with session_factory() as db, db.begin():
            await import_catalog(db, _write(tmp_path, rows))
            await db.execute(delete(Settings))

        async with session_factory() as db, db.begin():
            db.add(found)
            await db.flush()
            await find_links_for_new_songs(db, [found])
            db.add(Settings(id=SETTINGS_ID, find_spotify_links=False))
            db.add(off)
            await db.flush()
            await find_links_for_new_songs(db, [off])

        async with session_factory() as db:
            stored = await db.get(Song, found.id)
            skipped = await db.get(Song, off.id)
        assert stored.metadata_["listening_links"][0]["url"] == SPOTIFY
        assert stored.version == 1
        assert "listening_links" not in skipped.metadata_
    finally:
        async with session_factory() as db, db.begin():
            ids = [song.id for song in (found, off) if song.id is not None]
            await db.execute(delete(Song).where(Song.id.in_(ids)))
            await db.execute(delete(Settings))
            await db.execute(delete(CatalogSong))
        await engine.dispose()
