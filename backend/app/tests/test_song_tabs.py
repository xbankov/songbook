"""Per-song Guitar Pro tabs (#182)."""

import hashlib
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from app.config import settings
from app.database import get_db
from app.main import app
from app.models.song import Song, SongTab
from app.services.auth import create_access_token
from fastapi.testclient import TestClient

SONG_ID = uuid4()


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalar_one(self):
        return self.value


class _ListResult:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return self

    def all(self):
        return self.values

    def __iter__(self):
        return iter(self.values)


class _Session:
    def __init__(self, results: list):
        self.results = list(results)
        self.added: list = []
        self.deleted: list = []
        self.executed: list = []

    async def execute(self, statement, *args, **kwargs):
        self.executed.append(statement)
        if not self.results:
            raise AssertionError("unexpected query")
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def add(self, obj):
        self.added.append(obj)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def flush(self):
        now = datetime.now(timezone.utc)
        for obj in self.added:
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now

    async def refresh(self, obj):
        pass


def _tab(**overrides) -> SongTab:
    values = dict(
        id=uuid4(),
        song_id=SONG_ID,
        filename="riff.gp5",
        format="gp5",
        size=7,
        checksum="checksum",
        storage_name=f"{uuid4()}.gp5",
        is_default=False,
        created_at=datetime.now(timezone.utc),
    )
    values.update(overrides)
    return SongTab(**values)


def _call(db: _Session, method: str, url: str, **kwargs):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        return TestClient(app).request(
            method,
            url,
            headers={"Authorization": f"Bearer {create_access_token()}"},
            **kwargs,
        )
    finally:
        app.dependency_overrides.clear()


def test_upload_first_tab_is_default_and_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(0)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"GP5data", "application/octet-stream")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "riff.gp5"
    assert body["format"] == "gp5"
    assert body["size"] == 7
    assert body["is_default"] is True
    assert len(db.added) == 1
    stored = db.added[0]
    assert stored.checksum == hashlib.sha256(b"GP5data").hexdigest()
    assert (tmp_path / stored.storage_name).read_bytes() == b"GP5data"


def test_second_tab_is_not_default(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(1)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("solo.gpx", b"GPX", "application/octet-stream")},
    )

    assert response.status_code == 201
    assert response.json()["is_default"] is False


def test_upload_rejects_an_unsupported_extension(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    db = _Session([_ScalarResult(SONG_ID)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("notes.txt", b"text", "text/plain")},
    )

    assert response.status_code == 400
    assert "Guitar Pro file" in response.json()["detail"]
    assert db.added == []
    assert list(tmp_path.iterdir()) == []


def test_upload_rejects_a_large_file(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr("app.api.tabs.MAX_TAB_BYTES", 8)
    db = _Session([_ScalarResult(SONG_ID)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"123456789", "application/octet-stream")},
    )

    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_upload_rejects_a_long_filename(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    db = _Session([_ScalarResult(SONG_ID)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": (f"{'a' * 513}.gp5", b"GP5", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert "file name is too long" in response.json()["detail"].lower()
    assert list(tmp_path.iterdir()) == []


def test_set_default_clears_the_previous_default(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    tab = _tab(is_default=False)
    db = _Session([_ScalarResult(tab), _ScalarResult(None)])

    response = _call(
        db,
        "PATCH",
        f"/api/songs/{SONG_ID}/tabs/{tab.id}",
        json={"is_default": True},
    )

    assert response.status_code == 200
    assert response.json()["is_default"] is True
    assert tab.is_default is True
    assert len(db.executed) == 2


def test_cannot_unset_the_default_tab(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    tab = _tab(is_default=True)
    db = _Session([_ScalarResult(tab)])

    response = _call(
        db,
        "PATCH",
        f"/api/songs/{SONG_ID}/tabs/{tab.id}",
        json={"is_default": False},
    )

    assert response.status_code == 400
    assert tab.is_default is True


def test_delete_default_promotes_the_oldest_remaining_tab(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    tab = _tab(is_default=True)
    (tmp_path / tab.storage_name).write_bytes(b"old")
    replacement = _tab(song_id=SONG_ID)
    db = _Session([_ScalarResult(tab), _ScalarResult(replacement)])

    response = _call(db, "DELETE", f"/api/songs/{SONG_ID}/tabs/{tab.id}")

    assert response.status_code == 200
    assert tab in db.deleted
    assert replacement.is_default is True
    assert not (tmp_path / tab.storage_name).exists()


def test_download_returns_the_original_file(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    tab = _tab(filename="Riff in G.gp5")
    (tmp_path / tab.storage_name).write_bytes(b"GP5data")
    db = _Session([_ScalarResult(tab)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{tab.id}/file")

    assert response.status_code == 200
    assert response.content == b"GP5data"
    assert "Riff in G.gp5" in response.headers["content-disposition"]


def test_download_missing_file_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    tab = _tab()
    db = _Session([_ScalarResult(tab)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{tab.id}/file")

    assert response.status_code == 404


def test_tab_from_another_song_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    db = _Session([_ScalarResult(None)])

    response = _call(db, "DELETE", f"/api/songs/{SONG_ID}/tabs/{uuid4()}")

    assert response.status_code == 404


def test_delete_song_removes_tab_files(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    now = datetime.now(timezone.utc)
    song = Song(
        id=SONG_ID,
        title="Song",
        artist="Artist",
        capo=0,
        key=None,
        body="[G]la",
        metadata_={},
        version=1,
        created_at=now,
        updated_at=now,
    )
    song.tags = []
    tab = _tab()
    (tmp_path / tab.storage_name).write_bytes(b"GP5data")
    db = _Session([_ScalarResult(song), _ListResult([tab.storage_name])])

    response = _call(db, "DELETE", f"/api/songs/{SONG_ID}")

    assert response.status_code == 204
    assert song in db.deleted
    assert not (tmp_path / tab.storage_name).exists()


def test_tabs_require_auth():
    response = TestClient(app).get(f"/api/songs/{SONG_ID}/tabs")

    assert response.status_code == 401
