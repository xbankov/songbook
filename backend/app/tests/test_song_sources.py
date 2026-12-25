"""Song source provenance (#152)."""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models.song import SongSource
from app.services.auth import create_access_token

SONG_ID = uuid4()


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _ListResult:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return self

    def all(self):
        return self.values


class _Session:
    def __init__(self, results):
        self.results = list(results)

    async def execute(self, statement, *args, **kwargs):
        if not self.results:
            msg = "unexpected query"
            raise AssertionError(msg)
        return self.results.pop(0)


def _source(**overrides) -> SongSource:
    values = {
        "id": uuid4(),
        "song_id": SONG_ID,
        "source_type": "ultimate-guitar",
        "source_url": "https://tabs.ultimate-guitar.com/tab/a/b-chords-1",
        "fetched_at": datetime.now(UTC),
        "content_hash": "abc",
        "parser_version": "1",
    }
    values.update(overrides)
    return SongSource(**values)


def _call(db: _Session, method: str, url: str):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        return TestClient(app).request(
            method,
            url,
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()


def test_list_song_sources():
    source = _source()
    db = _Session([_ScalarResult(object()), _ListResult([source])])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/sources")

    assert response.status_code == 200
    body = response.json()
    assert body[0]["id"] == str(source.id)
    assert body[0]["source_type"] == "ultimate-guitar"
    assert body[0]["source_url"] == source.source_url
    assert body[0]["parser_version"] == "1"
    assert body[0]["fetched_at"].startswith("2026-")


def test_list_song_sources_for_a_missing_song_is_404():
    db = _Session([_ScalarResult(None)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/sources")

    assert response.status_code == 404
