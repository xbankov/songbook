"""Import pisnicky-akordy.cz song pages (#50)."""

import logging
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
import requests
from app.database import get_db
from app.main import app
from app.models.song import Song
from app.services import scraper
from app.services.auth import create_access_token
from app.services.pisnicky import (
    BLOCKED,
    NO_TEXT,
    normalise_chord,
    parse_pisnicky_html,
    parse_song_text,
)
from app.services.scraper import SongImportError, import_from_url
from fastapi.testclient import TestClient

FIXTURES = Path(__file__).parent / "fixtures"
SONG_HTML = (FIXTURES / "pisnicky_song.html").read_text()
CHALLENGE_STUB = (FIXTURES / "pisnicky_challenge_stub.html").read_text()
PISNICKY_URL = "https://pisnicky-akordy.cz/pokac/v-lese"


class _Session:
    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        pass

    async def refresh(self, obj):
        now = datetime.now(timezone.utc)
        for name, value in [
            ("id", uuid4()),
            ("version", 1),
            ("created_at", now),
            ("updated_at", now),
        ]:
            if getattr(obj, name, None) is None:
                setattr(obj, name, value)
        if isinstance(obj, Song):
            obj.tags = []


@pytest.fixture
def session():
    session = _Session()

    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    yield session
    app.dependency_overrides.clear()


@pytest.fixture
def serve(monkeypatch):
    monkeypatch.setattr(scraper, "fetch_url", lambda url, *args, **kwargs: SONG_HTML)


def _post(path: str, url: str = PISNICKY_URL):
    return TestClient(app).post(
        path,
        params={"url": url},
        headers={"Authorization": f"Bearer {create_access_token()}"},
    )


def test_parses_title_artist_and_body():
    song = parse_pisnicky_html(SONG_HTML)

    assert song.title == "V lese"
    assert song.artist == "Pokáč"
    body = str(song)
    assert "[D#]Dneska" in body
    assert "[G#]říkají" in body
    assert "[B]všude" in body
    assert "[Am]se" in body
    assert "Es," not in body


@pytest.mark.parametrize(
    "token, expected",
    [
        ("Es", "Eb"),
        ("As", "Ab"),
        ("H", "B"),
        ("B", "Bb"),
        ("Ces", "B"),
        ("Fes", "E"),
        ("His", "C"),
        ("Cb", "B"),
        ("Fb", "E"),
        ("B#", "C"),
        ("Ami", "Am"),
        ("Ami7", "Am7"),
        ("Esmi", "Ebm"),
        ("Fis", "F#"),
        ("Asus4", "Asus4"),
        ("Esus4", "Esus4"),
        ("Aisus4", "A#sus4"),
        ("Fisus4", "F#sus4"),
        ("Asmi", "Abm"),
        ("E7", "E7"),
        ("Cadd9", "Cadd9"),
        ("G7sus4", "G7sus4"),
        ("Hm7b5", "Bm7b5"),
        ("D/F#", "D/F#"),
        ("C,", "C"),
        ("|:", None),
        ("x2", None),
        ("N.C.", None),
        ("Ahoj", None),
        ("Dneska", None),
    ],
)
def test_normalise_chord(token, expected):
    assert normalise_chord(token) == expected


def test_chord_line_is_merged_at_its_columns():
    assert parse_song_text("Es    As\nHello world") == "[Eb]Hello [Ab]world"


def test_chord_list_is_dropped_from_the_top():
    assert parse_song_text("Es, As,\n\nEs    As\nHello world") == (
        "[Eb]Hello [Ab]world"
    )


def test_a_lyric_word_is_not_a_chord():
    assert parse_song_text("Ahoj") == "Ahoj"


def test_literal_brackets_in_lyrics_are_escaped():
    assert parse_song_text("Hello [world]") == "Hello (world)"
    page = (
        "<div id='songheader'><h1>T</h1><h2>A</h2></div>"
        "<div id='songtext'><pre>Hello [world]</pre></div>"
    )

    assert "(world)" in str(parse_pisnicky_html(page))


def test_challenge_stub_is_reported_as_blocked():
    with pytest.raises(SongImportError) as error:
        parse_pisnicky_html(CHALLENGE_STUB)
    assert str(error.value) == BLOCKED


def test_page_without_song_text_is_an_error():
    with pytest.raises(SongImportError, match="No song text"):
        parse_pisnicky_html("<html><h1>Some page</h1></html>")


def test_empty_song_text_is_an_error():
    with pytest.raises(SongImportError, match="No song text"):
        parse_pisnicky_html("<div id='songtext'><pre>   </pre></div>")


def test_title_falls_back_to_the_page_title():
    page = (
        "<html><head><title>Artist - Title - akordy a text písně</title></head>"
        "<body><pre>Es\nHello</pre></body></html>"
    )

    song = parse_pisnicky_html(page)

    assert song.title == "Title"
    assert song.artist == "Artist"


def test_import_from_url_dispatches_to_pisnicky(serve):
    song = import_from_url(PISNICKY_URL)

    assert song.title == "V lese"
    assert "Dneska" in str(song)


@pytest.mark.parametrize("path", ["/api/songs/import", "/api/search/import"])
def test_import_endpoints_save_inline_chords(serve, session, path):
    response = _post(path)

    assert response.status_code == (201 if path == "/api/songs/import" else 200)
    if path == "/api/songs/import":
        assert "[D#]Dneska" in session.added[0].body
        assert session.added[1].body == session.added[0].body
    else:
        assert "[D#]Dneska" in response.json()["body"]


def test_blocked_status_suggests_paste(session, monkeypatch):
    response = requests.Response()
    response.status_code = 403
    response.headers["cf-mitigated"] = "challenge"
    monkeypatch.setattr(
        scraper,
        "fetch_url",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            requests.HTTPError(response=response)
        ),
    )

    response = _post("/api/songs/import")

    assert response.status_code == 400
    assert response.json()["detail"] == BLOCKED
    assert session.added == []


def test_origin_outage_is_not_reported_as_a_challenge(session, monkeypatch):
    response = requests.Response()
    response.status_code = 503
    monkeypatch.setattr(
        scraper,
        "fetch_url",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            requests.HTTPError(response=response)
        ),
    )

    response = _post("/api/songs/import")

    assert response.status_code == 400
    assert "Could not download" in response.json()["detail"]
    assert BLOCKED not in response.json()["detail"]
    assert session.added == []


class _FakeResponse:
    def __init__(self, status_code=200, headers=None, chunks=()):
        self.status_code = status_code
        self.headers = headers or {}
        self.encoding = "utf-8"
        self._chunks = list(chunks)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=65536):
        yield from self._chunks


def test_fetch_url_rejects_a_redirect_to_an_internal_host(monkeypatch):
    page = _FakeResponse(302, {"location": "http://169.254.169.254/latest"})
    monkeypatch.setattr(scraper.requests, "get", lambda *args, **kwargs: page)

    with pytest.raises(SongImportError, match="unsupported host"):
        scraper.fetch_url(PISNICKY_URL, ("pisnicky-akordy.cz",))


def test_fetch_url_rejects_oversized_pages(monkeypatch):
    monkeypatch.setattr(scraper, "MAX_PAGE_BYTES", 10)
    page = _FakeResponse(200, chunks=[b"0123456789ABC"])
    monkeypatch.setattr(scraper.requests, "get", lambda *args, **kwargs: page)

    with pytest.raises(SongImportError, match="too large"):
        scraper.fetch_url(PISNICKY_URL, ("pisnicky-akordy.cz",))


def test_fetch_url_reads_a_reachable_page(monkeypatch):
    page = _FakeResponse(200, chunks=[b"<pre>[G]Hello</pre>"])
    monkeypatch.setattr(scraper.requests, "get", lambda *args, **kwargs: page)

    assert scraper.fetch_url(PISNICKY_URL, ("pisnicky-akordy.cz",)) == (
        "<pre>[G]Hello</pre>"
    )


def test_logged_url_escapes_control_characters(caplog, monkeypatch):
    monkeypatch.setattr(
        scraper,
        "fetch_url",
        lambda *args, **kwargs: (_ for _ in ()).throw(requests.ConnectionError("down")),
    )

    with caplog.at_level(logging.ERROR, logger="app.services.scraper"):
        with pytest.raises(SongImportError):
            import_from_url("https://pisnicky-akordy.cz/a\nFORGED")

    assert "\nFORGED" not in caplog.text
    assert "\\nFORGED" in caplog.text


def test_parser_failure_is_logged(caplog, monkeypatch):
    monkeypatch.setattr(
        scraper, "fetch_url", lambda url, *args, **kwargs: "<html>No song</html>"
    )

    with caplog.at_level(logging.WARNING, logger="app.services.scraper"):
        with pytest.raises(SongImportError, match="No song text"):
            import_from_url(PISNICKY_URL)

    assert "parse failed" in caplog.text
