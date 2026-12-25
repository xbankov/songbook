"""Streaming links per song: Spotify, Apple Music, YouTube Music or any page."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models.song import Song
from app.services.auth import create_access_token
from app.services.listening_links import (
    MAX_LINKS,
    InvalidListeningLinkError,
    parse_listening_link,
    parse_listening_links,
)

TRACK = "4uLU6hMCjMI75M1A2tKUQC"
SPOTIFY = f"https://open.spotify.com/track/{TRACK}"


@pytest.mark.parametrize(
    "text",
    [
        SPOTIFY,
        f"{SPOTIFY}?si=abc123",
        f"  open.spotify.com/track/{TRACK}/  ",
        f"https://open.spotify.com/intl-de/track/{TRACK}",
        f"https://www.open.spotify.com/track/{TRACK}",
        f"http://open.spotify.com/intl-pt-br/track/{TRACK}",
        f"spotify:track:{TRACK}",
    ],
)
def test_spotify_track_links_become_canonical(text):
    assert parse_listening_link(text) == {"service": "spotify", "url": SPOTIFY}


@pytest.mark.parametrize(
    "text",
    [
        "https://open.spotify.com/album/1DFixLWuPkv3KT3TnV35m3",
        "https://www.open.spotify.com/album/1DFixLWuPkv3KT3TnV35m3",
        "https://open.spotify.com/track/short",
        f"https://open.spotify.com/track/{TRACK}/extra",
        f"spotify:track:{TRACK}x",
    ],
)
def test_spotify_links_that_are_not_tracks_are_rejected(text):
    with pytest.raises(InvalidListeningLinkError):
        parse_listening_link(text)


def test_streaming_services_are_recognised_and_forced_to_https():
    assert parse_listening_link("http://music.apple.com/us/album/x/1?i=2") == {
        "service": "apple_music",
        "url": "https://music.apple.com/us/album/x/1?i=2",
    }
    assert parse_listening_link("music.youtube.com/watch?v=abc") == {
        "service": "youtube_music",
        "url": "https://music.youtube.com/watch?v=abc",
    }


def test_other_web_pages_are_kept_as_plain_links():
    assert parse_listening_link("https://bandcamp.com/track/píseň") == {
        "service": "link",
        "url": "https://bandcamp.com/track/píseň",
    }
    assert parse_listening_link("http://example.org/a")["url"] == "http://example.org/a"


@pytest.mark.parametrize(
    "text",
    [
        "javascript:alert(1)",
        "data:text/html,hi",
        "ftp://example.org/song.mp3",
        "https://user:secret@example.org/",
        "https://example.org/a b",
        "https://example.org/\nx",
        "https://example.org:port/",
        "https://[::1/",
        "https://localhost/",
        "not a link",
    ],
)
def test_unsafe_or_malformed_links_are_rejected(text):
    with pytest.raises(InvalidListeningLinkError):
        parse_listening_link(text)


def test_list_drops_blanks_and_duplicates_in_order():
    links = parse_listening_links(
        ["", "https://example.org/", f"spotify:track:{TRACK}", "  ", SPOTIFY]
    )
    assert links == [
        {"service": "link", "url": "https://example.org/"},
        {"service": "spotify", "url": SPOTIFY},
    ]


def test_list_is_limited():
    texts = [f"https://example.org/{n}" for n in range(MAX_LINKS + 1)]
    with pytest.raises(InvalidListeningLinkError, match="at most"):
        parse_listening_links(texts)
    assert len(parse_listening_links(texts[:MAX_LINKS])) == MAX_LINKS


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, song):
        self.song = song
        self.statements = []

    async def execute(self, statement, *args, **kwargs):
        self.statements.append(statement)
        return _Result(self.song)

    async def flush(self):
        pass

    async def refresh(self, obj):
        pass


def _song(metadata: dict) -> Song:
    now = datetime.now(UTC)
    song = Song(
        id=uuid4(),
        title="Song",
        artist="Artist",
        capo=0,
        key=None,
        body="[G]la",
        metadata_=metadata,
        version=3,
        created_at=now,
        updated_at=now,
    )
    song.tags = []
    return song


def _put(song: Song, payload, *, token: bool = True, session: _Session | None = None):
    session = session or _Session(song)

    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    headers = {"Authorization": f"Bearer {create_access_token()}"} if token else {}
    try:
        return TestClient(app).put(
            f"/api/songs/{song.id}/listening-links", json=payload, headers=headers
        )
    finally:
        app.dependency_overrides.clear()


def test_set_links_keeps_other_metadata_and_version():
    song = _song({"youtube_url": "https://www.youtube.com/watch?v=x"})

    response = _put(song, {"links": [f"spotify:track:{TRACK}"]})

    assert response.status_code == 200
    body = response.json()
    assert body["metadata"] == {
        "youtube_url": "https://www.youtube.com/watch?v=x",
        "listening_links": [{"service": "spotify", "url": SPOTIFY}],
    }
    assert body["version"] == 3


def test_set_links_locks_the_song_row():
    # Audio and YouTube changes edit the same metadata; without the row lock
    # a save running at the same time could overwrite the links.
    song = _song({})
    session = _Session(song)

    response = _put(song, {"links": [SPOTIFY]}, session=session)

    assert response.status_code == 200
    assert session.statements[0]._for_update_arg is not None


@pytest.mark.parametrize("payload", [{"links": []}, {"links": ["", " "]}, {}])
def test_empty_list_removes_links(payload):
    song = _song({"listening_links": [{"service": "spotify", "url": SPOTIFY}], "a": 1})

    response = _put(song, payload)

    assert response.status_code == 200
    assert response.json()["metadata"] == {"a": 1}


def test_invalid_link_is_rejected_and_nothing_changes():
    stored = [{"service": "spotify", "url": SPOTIFY}]
    song = _song({"listening_links": stored})

    response = _put(song, {"links": ["https://example.org/", "javascript:alert(1)"]})

    assert response.status_code == 422
    assert "javascript:alert(1)" in response.json()["detail"]
    assert song.metadata_ == {"listening_links": stored}


def test_overlong_link_is_rejected():
    song = _song({})

    response = _put(song, {"links": ["https://example.org/" + "a" * 2048]})

    assert response.status_code == 422
    assert song.metadata_ == {}


def test_setting_links_requires_login():
    song = _song({})

    response = _put(song, {"links": [SPOTIFY]}, token=False)

    assert response.status_code == 401
    assert song.metadata_ == {}
