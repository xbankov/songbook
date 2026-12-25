"""Song metadata catalog: Discover, the best known songs by genre (#348)."""

import asyncio
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import catalog as catalog_api
from app.database import get_db
from app.main import app as main_app
from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.models.song import Song, SongVersion
from app.services.catalog import import_catalog, library_matches, song_from_catalog
from app.tests.test_auth import auth_header
from app.tests.test_catalog import DATABASE_URL, EMPTY_ROW, _write, needs_postgres

SPOTIFY_ID = "4uLU6hMCjMI75M1A2tKUQC"
YOUTUBE_ID = "CDdvReNKKuk"


def _catalog_song(**overrides) -> CatalogSong:
    values = {
        "wikidata_id": "Q1",
        "title": "Amazing Grace",
        "artist": "Judy Collins; Joan Baez",
        "release_year": 1970,
        "genres": ["folk"],
        "spotify_track_id": SPOTIFY_ID,
        "youtube_video_id": YOUTUBE_ID,
        "isrc": None,
        "musicbrainz_recording_id": None,
        "popularity": 12,
    }
    return CatalogSong(**(values | overrides))


SONG_ID = uuid.uuid4()


@pytest.mark.parametrize(
    ("title", "artist"),
    [
        ("Amazing Grace", "Judy Collins; Joan Baez"),
        ("amazing grace!", "JOAN BÁEZ"),
        ("Amazing  Grace", "Judy Collins"),
    ],
)
def test_a_library_song_with_the_same_title_and_artist_matches(title, artist):
    song = _catalog_song()

    assert library_matches([song], [(SONG_ID, title, artist)]) == {"Q1": SONG_ID}


@pytest.mark.parametrize(
    ("title", "artist"),
    [
        ("Amazing Grace", "Someone Else"),
        ("Amazing Grace", "Unknown"),
        ("Amazing Grace (live)", "Judy Collins"),
    ],
)
def test_a_different_title_or_artist_does_not_match(title, artist):
    song = _catalog_song()

    assert library_matches([song], [(SONG_ID, title, artist)]) == {}


@pytest.mark.parametrize("artist", ["Unknown", "", "unknown"])
def test_a_song_without_an_artist_matches_an_unknown_artist(artist):
    song = _catalog_song(artist=None)

    assert library_matches([song], [(SONG_ID, "Amazing Grace", artist)]) == {
        "Q1": SONG_ID
    }
    assert library_matches([song], [(SONG_ID, "Amazing Grace", "Judy Collins")]) == {}


def test_each_catalog_song_gets_its_own_library_song():
    other_id = uuid.uuid4()
    songs = [_catalog_song(), _catalog_song(wikidata_id="Q2", title="Café")]
    library = [
        (other_id, "cafe", "Joan Baez"),
        (SONG_ID, "Amazing Grace", "Judy Collins"),
        (uuid.uuid4(), "Unrelated", "Judy Collins"),
    ]

    assert library_matches(songs, library) == {"Q1": SONG_ID, "Q2": other_id}


def test_a_catalog_song_becomes_a_song_without_chords_but_with_its_links():
    song = song_from_catalog(_catalog_song())

    assert (song.title, song.artist, song.body, song.capo) == (
        "Amazing Grace",
        "Judy Collins; Joan Baez",
        "",
        0,
    )
    assert song.metadata_ == {
        "listening_links": [
            {
                "service": "spotify",
                "url": f"https://open.spotify.com/track/{SPOTIFY_ID}",
            }
        ],
        "youtube_url": f"https://www.youtube.com/watch?v={YOUTUBE_ID}",
    }


def test_a_catalog_song_without_artist_or_links_gets_none():
    song = song_from_catalog(
        _catalog_song(artist=None, spotify_track_id=None, youtube_video_id=None)
    )

    assert song.artist == "Unknown"
    assert song.metadata_ == {}


class _FakeSession:
    """Answers `get` with `catalog_song` and records the added rows."""

    def __init__(self, catalog_song: CatalogSong | None = None):
        self.catalog_song = catalog_song
        self.added: list[object] = []

    async def get(self, model, key):
        assert model is CatalogSong
        if self.catalog_song and self.catalog_song.wikidata_id == key:
            return self.catalog_song
        return None

    def add(self, row):
        self.added.append(row)

    async def flush(self):
        # Fill what the database would set, so the song can be returned.
        now = datetime.now(UTC)
        for row in self.added:
            if isinstance(row, Song) and row.id is None:
                row.id = uuid.uuid4()
                row.version = 1
                row.created_at = row.updated_at = now

    async def refresh(self, row):
        pass

    async def commit(self):
        pass

    async def rollback(self):
        pass

    async def close(self):
        pass


@pytest.fixture
def api(monkeypatch):
    db = _FakeSession()
    calls = SimpleNamespace(top=[], genres=[], matched=[])

    async def override_get_db():
        yield db

    async def top(_db, genre, limit):
        calls.top.append((genre, limit))
        return [_catalog_song(), _catalog_song(wikidata_id="Q2", title="Other")]

    async def genres(_db, limit):
        calls.genres.append(limit)
        return [("folk", 2), ("rock", 1)]

    async def matches(_db, songs):
        calls.matched.append([song.wikidata_id for song in songs])
        return {"Q1": SONG_ID} if calls.match_q1 else {}

    calls.match_q1 = True
    monkeypatch.setattr(catalog_api, "top_catalog_songs", top)
    monkeypatch.setattr(catalog_api, "catalog_genres", genres)
    monkeypatch.setattr(catalog_api, "find_library_matches", matches)
    main_app.dependency_overrides[get_db] = override_get_db
    try:
        yield SimpleNamespace(db=db, calls=calls, client=TestClient(main_app))
    finally:
        main_app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/api/catalog/genres"),
        ("get", "/api/catalog/songs"),
        ("post", "/api/catalog/songs/Q1/library"),
    ],
)
def test_the_discover_routes_need_a_login(method, url):
    response = getattr(TestClient(main_app), method)(url)

    assert response.status_code == 401


def test_the_genres_route_lists_genres_with_their_song_counts(api):
    response = api.client.get("/api/catalog/genres", headers=auth_header())

    assert response.status_code == 200
    assert response.json() == [
        {"name": "folk", "song_count": 2},
        {"name": "rock", "song_count": 1},
    ]
    assert api.calls.genres == [200]


def test_the_songs_route_marks_the_songs_already_in_the_library(api):
    response = api.client.get(
        "/api/catalog/songs", params={"genre": "folk"}, headers=auth_header()
    )

    assert response.status_code == 200
    songs = response.json()
    assert [(s["wikidata_id"], s["library_song_id"]) for s in songs] == [
        ("Q1", str(SONG_ID)),
        ("Q2", None),
    ]
    assert songs[0]["spotify_track_id"] == SPOTIFY_ID
    assert api.calls.top == [("folk", 100)]
    assert api.calls.matched == [["Q1", "Q2"]]


@pytest.mark.parametrize(
    "params",
    [{"genre": ""}, {"genre": "g" * 101}, {"limit": 0}, {"limit": 101}],
)
def test_the_songs_route_rejects_bad_parameters(api, params):
    response = api.client.get(
        "/api/catalog/songs", params=params, headers=auth_header()
    )

    assert response.status_code == 422
    assert api.calls.top == []


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 1001}])
def test_the_genres_route_rejects_a_bad_limit(api, params):
    response = api.client.get(
        "/api/catalog/genres", params=params, headers=auth_header()
    )

    assert response.status_code == 422


def test_adding_a_song_creates_it_without_fetching_anything(api, monkeypatch):
    api.db.catalog_song = _catalog_song()
    api.calls.match_q1 = False

    def no_network(*args, **kwargs):
        msg = "adding a catalog song must not use the network"
        raise AssertionError(msg)

    monkeypatch.setattr(requests.Session, "request", no_network)
    monkeypatch.setattr(httpx.AsyncClient, "send", no_network)

    response = api.client.post("/api/catalog/songs/Q1/library", headers=auth_header())

    assert response.status_code == 201
    body = response.json()
    assert (body["title"], body["artist"], body["body"]) == (
        "Amazing Grace",
        "Judy Collins; Joan Baez",
        "",
    )
    assert body["metadata"]["youtube_url"].endswith(YOUTUBE_ID)
    song, version = api.db.added
    assert isinstance(song, Song)
    assert isinstance(version, SongVersion)
    assert (version.song_id, version.version, version.body) == (song.id, 1, "")


def test_adding_a_song_already_in_the_library_is_refused(api):
    api.db.catalog_song = _catalog_song()

    response = api.client.post("/api/catalog/songs/Q1/library", headers=auth_header())

    assert response.status_code == 409
    assert "already in your library" in response.json()["detail"]
    assert api.db.added == []


def test_adding_an_unknown_song_says_how_to_import_the_catalog(api):
    response = api.client.post("/api/catalog/songs/Q9/library", headers=auth_header())

    assert response.status_code == 404
    assert "python -m app.catalog import" in response.json()["detail"]


@pytest.mark.parametrize("wikidata_id", ["X1", "Q0", "Q1a", "Q" + "1" * 16])
def test_adding_a_song_rejects_a_bad_catalog_id(api, wikidata_id):
    response = api.client.post(
        f"/api/catalog/songs/{wikidata_id}/library", headers=auth_header()
    )

    assert response.status_code == 422
    assert api.db.added == []


@needs_postgres
async def test_discover_is_fast_and_marks_library_songs_on_a_full_catalog(tmp_path):
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    genres = ["rock", "pop", "folk", "jazz", "blues"]
    # About the size of the full catalog, with a few big genres.
    rows = [
        EMPTY_ROW
        | {
            "wikidata_id": f"Q{n}",
            "title": f"Song {n}",
            "artist": f"Artist {n % 1000}",
            "genres": f"{genres[n % 5]}|{genres[(n + 1) % 5]}",
            "popularity": str(n % 500),
        }
        for n in range(1, 100_001)
    ]
    rows.append(
        EMPTY_ROW
        | {
            "wikidata_id": "Q999999",
            "title": "Amazing Grace",
            "artist": "Judy Collins",
            "genres": "folk|bluegrass",
            "popularity": "1000",
            "spotify_track_id": SPOTIFY_ID,
        }
    )

    async def override_get_db():
        async with session_factory() as db:
            yield db
            await db.commit()

    main_app.dependency_overrides[get_db] = override_get_db
    transport = httpx.ASGITransport(app=main_app)
    try:
        async with session_factory() as db, db.begin():
            await db.execute(delete(Song))
            await import_catalog(db, _write(tmp_path, rows))
            await db.execute(text("ANALYZE catalog_songs"))

        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers=auth_header()
        ) as client:
            await client.get("/api/catalog/genres")
            started = time.perf_counter()
            genre_list = (await client.get("/api/catalog/genres")).json()
            top = (await client.get("/api/catalog/songs?genre=folk")).json()
            assert time.perf_counter() - started < 1

            assert genre_list[0] == {"name": "folk", "song_count": 40_001}
            assert len(top) == 100
            assert top[0]["wikidata_id"] == "Q999999"
            assert top[0]["library_song_id"] is None
            assert all("folk" in song["genres"] for song in top)

            added = await client.post("/api/catalog/songs/Q999999/library")
            assert added.status_code == 201
            assert added.json()["body"] == ""

            again = await client.post("/api/catalog/songs/Q999999/library")
            assert again.status_code == 409

            top = (await client.get("/api/catalog/songs?genre=folk")).json()
            assert top[0]["library_song_id"] == added.json()["id"]

        async with session_factory() as db:
            # Whether the planner picks the index depends on its cost guesses,
            # which vary between servers, so rule out the full scan and check
            # that the index can answer a genre filter at all. If it cannot,
            # the plan still shows a full scan.
            await db.execute(text("SET LOCAL enable_seqscan = off"))
            plan = await db.scalars(
                text(
                    "EXPLAIN SELECT * FROM catalog_songs "
                    "WHERE genres @> ARRAY['bluegrass']::varchar[]"
                )
            )
            assert "ix_catalog_songs_genres" in "\n".join(plan)
            songs = (await db.scalars(select(Song))).all()
            assert [song.title for song in songs] == ["Amazing Grace"]
    finally:
        main_app.dependency_overrides.pop(get_db, None)
        async with session_factory() as db, db.begin():
            await db.execute(delete(Song))
            await db.execute(delete(CatalogSong))
        await engine.dispose()
