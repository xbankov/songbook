"""Song metadata catalog: finding a song by its title and artist (#345)."""

import asyncio
import time
from types import SimpleNamespace

import pytest
from app.database import get_db
from app.main import app as main_app
from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.services.catalog import (
    catalog_key,
    find_catalog_song,
    import_catalog,
    lookup_keys,
)
from app.tests.test_auth import auth_header
from app.tests.test_catalog import (
    DATABASE_URL,
    EMPTY_ROW,
    ROW,
    _write,
    needs_postgres,
)
from fastapi.testclient import TestClient
from sqlalchemy import delete, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


@pytest.mark.parametrize(
    ("value", "key"),
    [
        ("Hey, Jude!", "hey jude"),
        ("  Café   del  Mar ", "cafe del mar"),
        ("STRASSE", "strasse"),
        ("Straße", "strasse"),
        ("Žluťoučký kůň", "zlutoucky kun"),
        ("Катюша", "катюша"),
        ("사랑해요", "사랑해요"),
        ("ﬁne_day", "fine day"),
        ("!!! ...", ""),
        ("", ""),
    ],
)
def test_the_key_ignores_case_accents_and_punctuation(value, key):
    assert catalog_key(value) == key


def test_a_long_title_gives_a_key_within_the_column_limit():
    # "ﬃ" unpacks to three letters; the key must still fit the index.
    assert len(catalog_key("ﬃ" * 500)) == 500
    assert catalog_key("a" * 499 + " b") == "a" * 499


def test_the_artist_keys_hold_each_performer_and_the_whole_list():
    assert lookup_keys("Amazing Grace", "Judy Collins; Joan Baez; ") == {
        "title_key": "amazing grace",
        "artist_keys": ["judy collins", "joan baez", "judy collins joan baez"],
    }
    assert lookup_keys("X", "Abba")["artist_keys"] == ["abba"]
    assert lookup_keys("X", None)["artist_keys"] == []


class _QuerySession:
    """Records the lookup query and answers with `song`."""

    def __init__(self, song=None):
        self.song = song
        self.queries: list[str] = []

    async def scalar(self, statement):
        self.queries.append(
            str(
                statement.compile(
                    dialect=postgresql.dialect(),
                    compile_kwargs={"literal_binds": True},
                )
            )
        )
        return self.song


async def test_the_lookup_uses_the_normalised_title_and_artist():
    db = _QuerySession()

    await find_catalog_song(db, "Amazing  GRACE!", "Joan Báez")

    [query] = db.queries
    assert "catalog_songs.title_key = 'amazing grace'" in query
    assert "'joan baez' = ANY (catalog_songs.artist_keys)" in query
    assert "ORDER BY catalog_songs.popularity DESC NULLS LAST" in query
    assert "LIMIT 1" in query


@pytest.mark.parametrize("artist", [None, "", " - "])
async def test_without_an_artist_any_performer_matches(artist):
    db = _QuerySession()

    await find_catalog_song(db, "Amazing Grace", artist)

    [query] = db.queries
    assert "artist_keys" not in query.split("FROM")[1]


async def test_a_title_without_words_finds_nothing_without_a_query():
    db = _QuerySession(song=object())

    assert await find_catalog_song(db, "?!") is None
    assert db.queries == []


@pytest.fixture
def api():
    db = _QuerySession()

    async def override_get_db():
        yield db

    main_app.dependency_overrides[get_db] = override_get_db
    try:
        yield SimpleNamespace(db=db, client=TestClient(main_app))
    finally:
        main_app.dependency_overrides.clear()


def test_the_match_route_needs_a_login():
    response = TestClient(main_app).get("/api/catalog/match?title=x")

    assert response.status_code == 401


def test_the_match_route_returns_the_song_and_its_links(api):
    api.db.song = CatalogSong(
        wikidata_id="Q1",
        title="Amazing Grace",
        artist="Judy Collins",
        release_year=1970,
        genres=["folk"],
        spotify_track_id="4uLU6hMCjMI75M1A2tKUQC",
        youtube_video_id="CDdvReNKKuk",
        isrc=None,
        musicbrainz_recording_id=None,
        popularity=12,
    )

    response = api.client.get(
        "/api/catalog/match",
        params={"title": "amazing grace", "artist": "judy collins"},
        headers=auth_header(),
    )

    assert response.status_code == 200
    assert response.json() == {
        "wikidata_id": "Q1",
        "title": "Amazing Grace",
        "artist": "Judy Collins",
        "release_year": 1970,
        "genres": ["folk"],
        "spotify_track_id": "4uLU6hMCjMI75M1A2tKUQC",
        "youtube_video_id": "CDdvReNKKuk",
        "isrc": None,
        "musicbrainz_recording_id": None,
        "popularity": 12,
    }


def test_the_match_route_says_when_nothing_matches(api):
    response = api.client.get(
        "/api/catalog/match", params={"title": "Unknown"}, headers=auth_header()
    )

    assert response.status_code == 404
    assert "python -m app.catalog import" in response.json()["detail"]


@pytest.mark.parametrize(
    "params",
    [{}, {"title": ""}, {"title": "x" * 501}, {"title": "x", "artist": "y" * 501}],
)
def test_the_match_route_rejects_a_missing_or_long_title(api, params):
    response = api.client.get(
        "/api/catalog/match", params=params, headers=auth_header()
    )

    assert response.status_code == 422
    assert api.db.queries == []


@needs_postgres
async def test_the_lookup_finds_the_best_song_quickly(tmp_path):
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    rows = [
        ROW,
        EMPTY_ROW | {"wikidata_id": "Q2", "title": "Amazing grace", "popularity": "40"},
        EMPTY_ROW | {"wikidata_id": "Q3", "title": "Café", "artist": "Žofie"},
    ]
    # Enough other songs that the planner prefers the index to a full scan.
    rows += [EMPTY_ROW | {"wikidata_id": f"Q{n}"} for n in range(10, 5010)]

    async def found(title: str, artist: str | None = None) -> str | None:
        async with session_factory() as db:
            song = await find_catalog_song(db, title, artist)
            return song.wikidata_id if song else None

    try:
        async with session_factory() as db:
            async with db.begin():
                await import_catalog(db, _write(tmp_path, rows))
                await db.execute(text("ANALYZE catalog_songs"))

        assert await found("AMAZING GRACE") == "Q2"
        assert await found("Amazing Grace", "joan baez") == "Q1"
        assert await found("Amazing Grace", "Judy Collins; Joan Baez") == "Q1"
        assert await found("Amazing Grace", "Someone Else") is None
        assert await found("cafe", "zofie") == "Q3"
        assert await found("Unknown") is None

        async with session_factory() as db:
            plan = await db.scalars(
                text(
                    "EXPLAIN SELECT * FROM catalog_songs "
                    "WHERE title_key = 'amazing grace'"
                )
            )
            assert "ix_catalog_songs_title_key" in "\n".join(plan)

            # Timed on an open connection, so only the query itself counts.
            await find_catalog_song(db, "Amazing Grace", "Judy Collins")
            started = time.perf_counter()
            song = await find_catalog_song(db, "Amazing Grace", "Judy Collins")
            assert time.perf_counter() - started < 0.05
            assert song.wikidata_id == "Q1"
    finally:
        async with session_factory() as db:
            async with db.begin():
                await db.execute(delete(CatalogSong))
        await engine.dispose()
