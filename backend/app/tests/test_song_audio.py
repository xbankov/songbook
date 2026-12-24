"""Per-song audio recording upload, download and delete."""

import io
import os
from uuid import uuid4

import pytest
from app.config import settings
from app.database import get_db
from app.main import app
from app.models.song import Song
from app.services.auth import create_access_token
from app.services.song_audio import (
    AudioTooLargeError,
    audio_extension,
    save_capped,
    stored_audio_name,
    upload_path,
)
from fastapi.testclient import TestClient

SONG_ID = uuid4()


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, song: Song | None):
        self.song = song

    async def execute(self, statement, *args, **kwargs):
        return _Result(self.song)

    async def flush(self):
        pass

    async def refresh(self, obj):
        pass

    async def commit(self):
        pass


def _song(metadata: dict | None = None) -> Song:
    return Song(id=SONG_ID, title="Song", metadata_=metadata or {})


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    return tmp_path


def _call(song: Song | None, method: str, **kwargs):
    async def override_get_db():
        yield _Session(song)

    app.dependency_overrides[get_db] = override_get_db
    try:
        return TestClient(app).request(
            method,
            f"/api/songs/{SONG_ID}/audio",
            headers={"Authorization": f"Bearer {create_access_token()}"},
            **kwargs,
        )
    finally:
        app.dependency_overrides.clear()


def _upload(song: Song, name: str, content: bytes, **kwargs):
    return _call(song, "POST", files={"file": (name, content, "audio/webm")}, **kwargs)


def test_upload_stores_the_file_and_metadata(upload_dir):
    song = _song({"youtube_url": "https://www.youtube.com/watch?v=x"})

    response = _upload(song, "recording.WEBM", b"webm-bytes")

    assert response.status_code == 200
    assert response.json() == {"audio_file": f"{SONG_ID}.webm", "size": 10}
    assert (upload_dir / f"{SONG_ID}.webm").read_bytes() == b"webm-bytes"
    assert song.metadata_ == {
        "youtube_url": "https://www.youtube.com/watch?v=x",
        "audio_file": f"{SONG_ID}.webm",
    }


@pytest.mark.parametrize("name", ["page.html", "image.svg", "take.webm.html", "noext"])
def test_upload_rejects_a_disallowed_extension(upload_dir, name):
    song = _song()

    response = _upload(song, name, b"<script>alert(1)</script>")

    assert response.status_code == 415
    assert "Choose an audio file" in response.json()["detail"]
    assert ".webm" in response.json()["detail"]
    assert list(upload_dir.iterdir()) == []
    assert song.metadata_ == {}


def test_upload_rejects_an_oversized_file_while_streaming(upload_dir, monkeypatch):
    monkeypatch.setattr("app.api.song_media.MAX_AUDIO_BYTES", 8)
    song = _song({"audio_file": f"{SONG_ID}.mp3"})
    (upload_dir / f"{SONG_ID}.mp3").write_bytes(b"old")

    response = _upload(song, "take.webm", b"123456789")

    assert response.status_code == 413
    assert "50 MB" in response.json()["detail"]
    # The previous recording and its metadata stay; no partial file is left.
    assert sorted(p.name for p in upload_dir.iterdir()) == [f"{SONG_ID}.mp3"]
    assert song.metadata_ == {"audio_file": f"{SONG_ID}.mp3"}


def test_upload_rejects_an_oversized_body_before_parsing(monkeypatch):
    from starlette.formparsers import MultiPartParser

    parsed = []

    async def spy(self, *args, **kwargs):
        parsed.append(True)
        msg = "the body must not be parsed"
        raise AssertionError(msg)

    monkeypatch.setattr(MultiPartParser, "parse", spy)

    response = TestClient(app).post(
        f"/api/songs/{SONG_ID}/audio",
        headers={
            "Authorization": f"Bearer {create_access_token()}",
            "Content-Length": str(52 * 1024 * 1024),
        },
        content=b"x",
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "That file is too large. The limit is 50 MB."
    assert parsed == []


def test_upload_requires_content_length():
    response = TestClient(app).post(
        f"/api/songs/{SONG_ID}/audio",
        headers={"Authorization": f"Bearer {create_access_token()}"},
        content=iter([b"x"]),
    )

    assert response.status_code == 411


def test_upload_requires_auth_before_the_body_is_parsed():
    response = TestClient(app).post(
        f"/api/songs/{SONG_ID}/audio",
        files={"file": ("take.webm", b"data", "audio/webm")},
    )

    assert response.status_code == 401


def test_upload_rejects_an_empty_file(upload_dir):
    song = _song()

    response = _upload(song, "take.webm", b"")

    assert response.status_code == 400
    assert list(upload_dir.iterdir()) == []
    assert song.metadata_ == {}


def test_upload_for_a_missing_song_is_404():
    response = _upload(None, "take.webm", b"data")

    assert response.status_code == 404


def test_replacing_audio_leaves_one_file_per_song(upload_dir):
    song = _song()
    other = upload_dir / "someone-else.mp3"
    other.write_bytes(b"other")

    assert _upload(song, "take.mp3", b"first").status_code == 200
    assert _upload(song, "take.m4a", b"second").status_code == 200
    assert _upload(song, "take.m4a", b"third").status_code == 200

    assert sorted(p.name for p in upload_dir.iterdir()) == sorted(
        [f"{SONG_ID}.m4a", "someone-else.mp3"]
    )
    assert (upload_dir / f"{SONG_ID}.m4a").read_bytes() == b"third"
    assert song.metadata_ == {"audio_file": f"{SONG_ID}.m4a"}


def test_replacing_audio_keeps_the_old_file_when_the_commit_fails(
    upload_dir, monkeypatch
):
    song = _song()
    assert _upload(song, "take.mp3", b"first").status_code == 200

    async def failing_commit(self):
        msg = "database down"
        raise RuntimeError(msg)

    monkeypatch.setattr(_Session, "commit", failing_commit)
    with pytest.raises(RuntimeError, match="database down"):
        _upload(song, "take.m4a", b"second")

    assert (upload_dir / f"{SONG_ID}.mp3").read_bytes() == b"first"


def test_replacing_audio_never_removes_a_file_outside_the_song(upload_dir):
    victim = upload_dir / "keep.txt"
    victim.write_bytes(b"keep")
    song = _song({"audio_file": "keep.txt"})

    assert _upload(song, "take.webm", b"data").status_code == 200

    assert victim.exists()


@pytest.mark.parametrize(
    ("ext", "media_type"),
    [(".webm", "audio/webm"), (".mp3", "audio/mpeg"), (".m4a", "audio/mp4")],
)
def test_download_sends_an_audio_type_and_nosniff(upload_dir, ext, media_type):
    (upload_dir / f"{SONG_ID}{ext}").write_bytes(b"audio")
    song = _song({"audio_file": f"{SONG_ID}{ext}"})

    response = _call(song, "GET")

    assert response.status_code == 200
    assert response.content == b"audio"
    assert response.headers["content-type"] == media_type
    assert response.headers["x-content-type-options"] == "nosniff"


def test_download_serves_an_old_unknown_extension_as_plain_bytes(upload_dir):
    (upload_dir / f"{SONG_ID}.html").write_bytes(b"<script></script>")
    song = _song({"audio_file": f"{SONG_ID}.html"})

    response = _call(song, "GET")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name", ["../secret.mp3", "/etc/passwd", "other.mp3", 7])
def test_download_refuses_a_name_outside_the_song(upload_dir, name):
    (upload_dir / "other.mp3").write_bytes(b"other")
    song = _song({"audio_file": name})

    response = _call(song, "GET")

    assert response.status_code == 404


def test_delete_removes_the_file_and_metadata(upload_dir):
    (upload_dir / f"{SONG_ID}.webm").write_bytes(b"audio")
    song = _song({"audio_file": f"{SONG_ID}.webm", "a": 1})

    response = _call(song, "DELETE")

    assert response.status_code == 200
    assert list(upload_dir.iterdir()) == []
    assert song.metadata_ == {"a": 1}


def test_delete_never_removes_a_file_outside_the_song(upload_dir):
    victim = upload_dir / "keep.txt"
    victim.write_bytes(b"keep")
    song = _song({"audio_file": "keep.txt"})

    assert _call(song, "DELETE").status_code == 200

    assert victim.exists()
    assert song.metadata_ == {}


def test_audio_extension():
    assert audio_extension("Take.OPUS") == ".opus"
    assert audio_extension("take.webm.html") is None
    assert audio_extension("webm") is None


def test_stored_audio_name():
    assert stored_audio_name(SONG_ID, f"{SONG_ID}.webm") == f"{SONG_ID}.webm"
    assert stored_audio_name(SONG_ID, f"{uuid4()}.webm") is None
    assert stored_audio_name(SONG_ID, f"sub/{SONG_ID}.webm") is None
    assert stored_audio_name(SONG_ID, str(SONG_ID)) is None
    assert stored_audio_name(SONG_ID, None) is None


def test_upload_path_stays_inside_the_upload_folder(tmp_path):
    base = os.path.realpath(tmp_path)
    assert upload_path(str(tmp_path), f"{SONG_ID}.webm") == os.path.join(
        base, f"{SONG_ID}.webm"
    )
    for name in ("../x.webm", "/etc/passwd", "", "."):
        with pytest.raises(ValueError):
            upload_path(str(tmp_path), name)


def test_save_capped_writes_in_chunks_and_stops_past_the_limit(tmp_path):
    target = tmp_path / "out"

    assert save_capped(io.BytesIO(b"x" * 3_000_000), str(target), 3_000_000) == (
        3_000_000
    )
    assert os.path.getsize(target) == 3_000_000

    with pytest.raises(AudioTooLargeError):
        save_capped(io.BytesIO(b"x" * 3_000_001), str(target), 3_000_000)
