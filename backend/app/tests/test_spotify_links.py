"""Finding a song's Spotify link in the local catalog (#346)."""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.database import get_db
from app.main import app
from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.models.song import Song
from app.services.catalog import import_catalog
from app.services.listening_links import (
    MAX_LINKS,
    InvalidListeningLinkError,
    keep_found_details,
)
from app.services.spotify_links import (
    SpotifyLinkExistsError,
    attach_spotify_link,
    find_spotify_tracks,
)
from app.tests.test_auth import auth_header
from app.tests.test_catalog import DATABASE_URL, EMPTY_ROW, _write, needs_postgres

TRACK = "4uLU6hMCjMI75M1A2tKUQC"
OTHER = "7GhIk7Il098yCjg4BQjzvb"
THIRD = "0VjIjW4GlUZAMYd2vXMi3b"
FOURTH = "3n3Ppam7vgaVa1iaRUc9Lp"
SPOTIFY = f"https://open.spotify.com/track/{TRACK}"


def _track(wikidata_id: str, track: str | None, artist: str | None = "Abba"):
    return CatalogSong(
        wikidata_id=wikidata_id,
        title="Dancing Queen",
        artist=artist,
        spotify_track_id=track,
    )


def _song(metadata: dict, artist: str = "ABBA") -> Song:
    now = datetime.now(UTC)
    song = Song(
        id=uuid4(),
        title="Dancing  queen!",
        artist=artist,
        capo=0,
        key=None,
        body="",
        metadata_=metadata,
        version=2,
        created_at=now,
        updated_at=now,
    )
    song.tags = []
    return song


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    """Answers the song load, then each catalog query with the next list."""

    def __init__(self, song=None, answers=(), catalog=None):
        self.song = song
        self.answers = list(answers)
        self.catalog = catalog or {}
        self.queries: list[str] = []
        self.statements = []
        self.flushed = False

    async def execute(self, statement, *args, **kwargs):
        self.statements.append(statement)
        return _Result(self.song)

    async def scalars(self, statement):
        self.queries.append(
            str(
                statement.compile(
                    dialect=postgresql.dialect(),
                    compile_kwargs={"literal_binds": True},
                )
            )
        )
        return iter(self.answers.pop(0))

    async def get(self, model, key):
        return self.catalog.get(key)

    async def flush(self):
        self.flushed = True

    async def refresh(self, obj):
        pass


async def test_one_track_by_the_artist_is_a_certain_match():
    # The same recording listed twice still counts as one track.
    db = _Session(answers=[[_track("Q1", TRACK), _track("Q2", TRACK)]])

    lookup = await find_spotify_tracks(db, "Dancing Queen!", "ABBA")

    assert lookup.match.wikidata_id == "Q1"
    assert lookup.candidates == []
    [query] = db.queries
    assert "catalog_songs.title_key = 'dancing queen'" in query
    assert "'abba' = ANY (catalog_songs.artist_keys)" in query
    assert "catalog_songs.spotify_track_id IS NOT NULL" in query


async def test_several_tracks_by_the_artist_are_only_offered():
    by_artist = [_track("Q1", TRACK), _track("Q2", OTHER)]
    by_title = [_track("Q3", THIRD, "Someone"), _track("Q1", TRACK)]
    db = _Session(answers=[by_artist, by_title])

    lookup = await find_spotify_tracks(db, "Dancing Queen", "Abba")

    assert lookup.match is None
    assert [c.wikidata_id for c in lookup.candidates] == ["Q1", "Q2", "Q3"]


async def test_a_title_by_someone_else_is_only_offered_and_capped():
    by_title = [
        _track(f"Q{n}", t, "X") for n, t in enumerate([TRACK, OTHER, THIRD, FOURTH])
    ]
    db = _Session(answers=[[], by_title])

    lookup = await find_spotify_tracks(db, "Dancing Queen", "Abba")

    assert lookup.match is None
    assert [c.spotify_track_id for c in lookup.candidates] == [TRACK, OTHER, THIRD]


@pytest.mark.parametrize("artist", [None, "", "Unknown", " unknown "])
async def test_without_an_artist_nothing_is_certain(artist):
    db = _Session(answers=[[_track("Q1", TRACK)]])

    lookup = await find_spotify_tracks(db, "Dancing Queen", artist)

    assert lookup.match is None
    assert [c.wikidata_id for c in lookup.candidates] == ["Q1"]
    [query] = db.queries
    assert "artist_keys" not in query.split("WHERE")[1]


async def test_a_title_without_words_finds_nothing_without_a_query():
    db = _Session()

    lookup = await find_spotify_tracks(db, "?!", "Abba")

    assert lookup.match is None
    assert lookup.candidates == []
    assert db.queries == []


def test_attaching_records_how_the_link_was_found():
    song = _song({"listening_links": [{"service": "link", "url": "https://a.org/"}]})

    attach_spotify_link(song, _track("Q1", TRACK), "high")

    first, link = song.metadata_["listening_links"]
    assert first == {"service": "link", "url": "https://a.org/"}
    assert link == {
        "service": "spotify",
        "url": SPOTIFY,
        "found": {
            "source": "catalog",
            "confidence": "high",
            "found_on": datetime.now(UTC).date().isoformat(),
            "wikidata_id": "Q1",
            "title": "Dancing Queen",
            "artist": "Abba",
        },
    }


def test_attaching_never_replaces_a_spotify_link():
    stored = [{"service": "spotify", "url": f"https://open.spotify.com/track/{OTHER}"}]
    song = _song({"listening_links": stored})

    with pytest.raises(SpotifyLinkExistsError):
        attach_spotify_link(song, _track("Q1", TRACK), "chosen")
    assert song.metadata_ == {"listening_links": stored}


def test_attaching_respects_the_link_limit():
    stored = [
        {"service": "link", "url": f"https://a.org/{n}"} for n in range(MAX_LINKS)
    ]
    song = _song({"listening_links": stored})

    with pytest.raises(InvalidListeningLinkError):
        attach_spotify_link(song, _track("Q1", TRACK), "high")
    assert len(song.metadata_["listening_links"]) == MAX_LINKS


def test_attaching_needs_a_track():
    with pytest.raises(ValueError, match="no Spotify track"):
        attach_spotify_link(_song({}), _track("Q1", None), "high")


def test_unchanged_links_keep_how_they_were_found():
    found = {"source": "catalog", "confidence": "high"}
    previous = [
        {"service": "spotify", "url": SPOTIFY, "found": found},
        {"service": "link", "url": "https://a.org/"},
        "not a link",
    ]
    links = [
        {"service": "link", "url": "https://b.org/"},
        {"service": "spotify", "url": SPOTIFY},
    ]

    assert keep_found_details(links, previous) == [
        {"service": "link", "url": "https://b.org/"},
        {"service": "spotify", "url": SPOTIFY, "found": found},
    ]
    changed = [{"service": "spotify", "url": f"https://open.spotify.com/track/{OTHER}"}]
    assert keep_found_details(changed, previous) == changed
    assert keep_found_details(links, None) == links


def _call(method: str, path: str, session: _Session, json=None, *, token=True):
    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    headers = auth_header() if token else {}
    try:
        return TestClient(app).request(method, path, json=json, headers=headers)
    finally:
        app.dependency_overrides.clear()


def test_the_find_route_attaches_a_certain_match():
    song = _song({"youtube_url": "https://www.youtube.com/watch?v=x"})
    session = _Session(song, answers=[[_track("Q1", TRACK)]])

    response = _call("POST", f"/api/songs/{song.id}/spotify-link/find", session)

    assert response.status_code == 200
    body = response.json()
    assert body["found"] == {
        "wikidata_id": "Q1",
        "title": "Dancing Queen",
        "artist": "Abba",
        "spotify_track_id": TRACK,
    }
    assert body["candidates"] == []
    [link] = body["song"]["metadata"]["listening_links"]
    assert link["url"] == SPOTIFY
    assert link["found"]["confidence"] == "high"
    assert (
        body["song"]["metadata"]["youtube_url"] == "https://www.youtube.com/watch?v=x"
    )
    assert body["song"]["version"] == 2
    assert session.flushed
    # Two lookups for one song must not both attach a link.
    assert session.statements[0]._for_update_arg is not None


def test_the_find_route_offers_candidates_without_saving():
    song = _song({})
    session = _Session(song, answers=[[], [_track("Q1", TRACK, "Other")]])

    response = _call("POST", f"/api/songs/{song.id}/spotify-link/find", session)

    assert response.status_code == 200
    body = response.json()
    assert body["found"] is None
    assert [c["spotify_track_id"] for c in body["candidates"]] == [TRACK]
    assert body["song"]["metadata"] == {}
    assert song.metadata_ == {}
    assert not session.flushed


def test_the_find_route_says_when_nothing_is_found():
    song = _song({})
    session = _Session(song, answers=[[], []])

    response = _call("POST", f"/api/songs/{song.id}/spotify-link/find", session)

    assert response.status_code == 200
    assert response.json()["found"] is None
    assert response.json()["candidates"] == []


def test_the_find_route_keeps_a_manual_link():
    stored = [{"service": "spotify", "url": f"https://open.spotify.com/track/{OTHER}"}]
    song = _song({"listening_links": stored})
    session = _Session(song)

    response = _call("POST", f"/api/songs/{song.id}/spotify-link/find", session)

    assert response.status_code == 409
    assert "Remove it" in response.json()["detail"]
    assert session.queries == []
    assert song.metadata_ == {"listening_links": stored}


def test_choosing_a_candidate_attaches_it():
    song = _song({})
    session = _Session(song, catalog={"Q1": _track("Q1", TRACK)})

    response = _call(
        "PUT", f"/api/songs/{song.id}/spotify-link", session, {"wikidata_id": "Q1"}
    )

    assert response.status_code == 200
    [link] = response.json()["metadata"]["listening_links"]
    assert link["url"] == SPOTIFY
    assert link["found"]["confidence"] == "chosen"


@pytest.mark.parametrize("catalog", [{}, {"Q1": _track("Q1", None)}])
def test_choosing_a_track_the_catalog_lacks_is_refused(catalog):
    song = _song({})
    session = _Session(song, catalog=catalog)

    response = _call(
        "PUT", f"/api/songs/{song.id}/spotify-link", session, {"wikidata_id": "Q1"}
    )

    assert response.status_code == 404
    assert "Look up the link again" in response.json()["detail"]
    assert song.metadata_ == {}


def test_choosing_never_replaces_a_spotify_link():
    stored = [{"service": "spotify", "url": f"https://open.spotify.com/track/{OTHER}"}]
    song = _song({"listening_links": stored})
    session = _Session(song, catalog={"Q1": _track("Q1", TRACK)})

    response = _call(
        "PUT", f"/api/songs/{song.id}/spotify-link", session, {"wikidata_id": "Q1"}
    )

    assert response.status_code == 409
    assert song.metadata_ == {"listening_links": stored}


@pytest.mark.parametrize("wikidata_id", ["", "Q0", "x", "Q1 OR 1=1"])
def test_choosing_checks_the_catalog_id(wikidata_id):
    song = _song({})

    response = _call(
        "PUT",
        f"/api/songs/{song.id}/spotify-link",
        _Session(song),
        {"wikidata_id": wikidata_id},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "spotify-link/find"), ("PUT", "spotify-link")],
)
def test_the_spotify_routes_need_a_login(method, path):
    song = _song({})

    response = _call(
        method,
        f"/api/songs/{song.id}/{path}",
        _Session(song),
        {"wikidata_id": "Q1"},
        token=False,
    )

    assert response.status_code == 401


def test_editing_other_links_keeps_how_the_spotify_link_was_found():
    found = {"source": "catalog", "confidence": "high"}
    song = _song(
        {"listening_links": [{"service": "spotify", "url": SPOTIFY, "found": found}]}
    )

    response = _call(
        "PUT",
        f"/api/songs/{song.id}/listening-links",
        _Session(song),
        {"links": [SPOTIFY, "https://a.org/"]},
    )

    assert response.status_code == 200
    assert response.json()["metadata"]["listening_links"] == [
        {"service": "spotify", "url": SPOTIFY, "found": found},
        {"service": "link", "url": "https://a.org/"},
    ]


@needs_postgres
async def test_the_lookup_reads_the_imported_catalog(tmp_path):
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    queen = EMPTY_ROW | {"title": "Dancing Queen", "artist": "ABBA"}
    rows = [
        queen | {"wikidata_id": "Q1", "spotify_track_id": TRACK, "popularity": "9"},
        queen | {"wikidata_id": "Q2", "spotify_track_id": TRACK},
        queen
        | {"wikidata_id": "Q3", "artist": "Cover Band", "spotify_track_id": OTHER},
        queen | {"wikidata_id": "Q4", "artist": "No Link"},
    ]
    try:
        async with session_factory() as db, db.begin():
            await import_catalog(db, _write(tmp_path, rows))

        async with session_factory() as db:
            certain = await find_spotify_tracks(db, "dancing queen", "Abba")
            offered = await find_spotify_tracks(db, "Dancing Queen", "Unknown")
            other = await find_spotify_tracks(db, "Dancing Queen", "No Link")

        assert certain.match.wikidata_id == "Q1"
        assert [c.wikidata_id for c in offered.candidates] == ["Q1", "Q3"]
        assert other.match is None
        assert [c.wikidata_id for c in other.candidates] == ["Q1", "Q3"]
    finally:
        async with session_factory() as db, db.begin():
            await db.execute(delete(CatalogSong))
        await engine.dispose()
