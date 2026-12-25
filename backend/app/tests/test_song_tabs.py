"""Per-song scores and tabs: Guitar Pro and MusicXML files (#182)."""

import asyncio
import hashlib
import io
import zipfile
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser

from app.api.tabs import upload_tab
from app.database import get_db
from app.main import MAX_TAB_BYTES, app, upload_is_too_large
from app.models.song import Song, SongTab
from app.services import midi_score, song_tabs
from app.services.auth import create_access_token
from app.tests.midi_files import two_track_midi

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


class _Session:
    def __init__(self, results: list):
        self.results = list(results)
        self.added: list = []
        self.deleted: list = []
        self.executed: list = []

    async def execute(self, statement, *args, **kwargs):
        self.executed.append(statement)
        if not self.results:
            msg = "unexpected query"
            raise AssertionError(msg)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def add(self, obj):
        self.added.append(obj)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def flush(self):
        now = datetime.now(UTC)
        for obj in self.added:
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now

    async def refresh(self, obj):
        pass


def _tab(**overrides) -> SongTab:
    values = {
        "id": uuid4(),
        "song_id": SONG_ID,
        "filename": "riff.gp5",
        "format": "gp5",
        "size": 7,
        "checksum": hashlib.sha256(b"GP5data").hexdigest(),
        "content": b"GP5data",
        "is_default": False,
        "created_at": datetime.now(UTC),
    }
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


def test_upload_first_tab_is_default_and_stored():
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(None), _ScalarResult(0)])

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
    assert stored.content == b"GP5data"
    assert stored.checksum == hashlib.sha256(b"GP5data").hexdigest()


def test_second_tab_is_not_default():
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(None), _ScalarResult(1)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("solo.gpx", b"GPX", "application/octet-stream")},
    )

    assert response.status_code == 201
    assert response.json()["is_default"] is False


def test_upload_rejects_more_than_the_per_song_limit():
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(None), _ScalarResult(20)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"GP5data", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert "at most 20 tabs" in response.json()["detail"]
    assert db.added == []


def test_upload_retry_returns_the_existing_tab():
    existing = _tab(filename="riff.gp5")
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(existing)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"GP5data", "application/octet-stream")},
    )

    assert response.status_code == 201
    assert response.json()["id"] == str(existing.id)
    assert db.added == []
    dedupe_sql = str(db.executed[1])
    assert "song_tabs.song_id" in dedupe_sql
    assert "song_tabs.checksum" in dedupe_sql


def test_upload_rejects_an_unsupported_extension():
    db = _Session([_ScalarResult(SONG_ID)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("notes.txt", b"text", "text/plain")},
    )

    assert response.status_code == 400
    assert "Choose a Guitar Pro, MusicXML or MIDI file" in response.json()["detail"]
    assert db.added == []


MUSICXML = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN"'
    b' "http://www.musicxml.org/dtds/partwise.dtd">\n'
    b'<score-partwise version="4.0"><part-list/></score-partwise>'
)


def _mxl(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


CONTAINER = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b"<container><rootfiles>"
    b'<rootfile full-path="score.musicxml" '
    b'media-type="application/vnd.recordare.musicxml+xml"/>'
    b"</rootfiles></container>"
)


def _upload(filename: str, content: bytes):
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(None), _ScalarResult(0)])
    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": (filename, content, "application/octet-stream")},
    )
    return db, response


@pytest.mark.parametrize(
    ("filename", "content", "stored_format"),
    [
        ("score.musicxml", MUSICXML, "musicxml"),
        ("Score.XML", MUSICXML, "musicxml"),
        (
            "timewise.xml",
            b'<score-timewise version="4.0"><part-list/></score-timewise>',
            "musicxml",
        ),
        (
            "score.mxl",
            _mxl({"META-INF/container.xml": CONTAINER, "score.musicxml": MUSICXML}),
            "mxl",
        ),
    ],
)
def test_upload_accepts_musicxml(filename, content, stored_format):
    db, response = _upload(filename, content)

    assert response.status_code == 201
    assert response.json()["format"] == stored_format
    assert response.json()["filename"] == filename
    assert db.added[0].content == content


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("notes.xml", b'<?xml version="1.0"?><svg><g/></svg>'),
        ("broken.xml", b"<score-partwise"),
        ("text.xml", b"just some text"),
        ("renamed.musicxml", b"GP5data"),
    ],
)
def test_upload_rejects_xml_that_is_not_musicxml(filename, content):
    db, response = _upload(filename, content)

    assert response.status_code == 400
    assert "not a MusicXML score" in response.json()["detail"]
    assert db.added == []


@pytest.mark.parametrize(
    "content",
    [
        b"not a zip archive",
        _mxl({"score.musicxml": MUSICXML}),
        _mxl({"META-INF/container.xml": CONTAINER}),
        _mxl({"META-INF/container.xml": b"<container", "score.musicxml": MUSICXML}),
        _mxl({"META-INF/container.xml": b"<container/>", "score.musicxml": MUSICXML}),
        _mxl(
            {
                "META-INF/container.xml": CONTAINER,
                "score.musicxml": b"<html><body/></html>",
            }
        ),
    ],
)
def test_upload_rejects_an_mxl_that_is_not_compressed_musicxml(content):
    db, response = _upload("score.mxl", content)

    assert response.status_code == 400
    assert "not a compressed MusicXML score" in response.json()["detail"]
    assert db.added == []


def test_upload_rejects_an_mxl_with_an_oversized_container():
    # Whitespace compresses to almost nothing, so this is a small upload
    # whose container would inflate far past the cap.
    container = CONTAINER + b" " * (song_tabs.MAX_MXL_CONTAINER_BYTES + 1)
    content = _mxl({"META-INF/container.xml": container, "score.musicxml": MUSICXML})
    assert len(content) < 10 * 1024

    db, response = _upload("score.mxl", content)

    assert response.status_code == 400
    assert "not a compressed MusicXML score" in response.json()["detail"]
    assert db.added == []


@pytest.mark.parametrize("filename", ["padded.musicxml", "padded.mxl"])
def test_upload_rejects_a_score_whose_root_starts_past_the_read_limit(filename):
    # The padding is a comment after the XML declaration, so the whole score
    # is valid MusicXML and only the read limit makes it fail. Whitespace
    # compresses to almost nothing, so the .mxl is a small upload whose score
    # would inflate far past the limit.
    padding = b"<!--" + b" " * song_tabs.MAX_XML_HEAD_BYTES + b"-->\n"
    score = MUSICXML.replace(b"<score-partwise", padding + b"<score-partwise", 1)
    _event, root = next(song_tabs._parse_events(io.BytesIO(score)))
    assert root.tag == "score-partwise"
    if filename.endswith(".mxl"):
        content = _mxl({"META-INF/container.xml": CONTAINER, "score.musicxml": score})
        assert len(content) < 10 * 1024
    else:
        content = score

    db, response = _upload(filename, content)

    assert response.status_code == 400
    assert "not a" in response.json()["detail"]
    assert db.added == []


def test_score_read_stops_at_the_limit():
    class _CountingReader(io.BytesIO):
        requested = 0

        def read(self, size=-1):
            self.requested += size if size >= 0 else 1 << 62
            return super().read(size)

    source = _CountingReader(b" " * (song_tabs.MAX_XML_HEAD_BYTES * 3) + MUSICXML)

    assert song_tabs._xml_root(source) is None
    assert source.requested <= song_tabs.MAX_XML_HEAD_BYTES


def _encrypt_first_member(archive: bytes) -> bytes:
    """Set the encrypted flag on the first member, as a password tool would."""
    data = bytearray(archive)
    data[6] |= 0x1  # local file header
    central = data.find(b"PK\x01\x02")
    data[central + 8] |= 0x1  # central directory entry
    return bytes(data)


def test_upload_rejects_an_encrypted_mxl():
    content = _encrypt_first_member(
        _mxl({"META-INF/container.xml": CONTAINER, "score.musicxml": MUSICXML})
    )

    db, response = _upload("score.mxl", content)

    assert response.status_code == 400
    assert "not a compressed MusicXML score" in response.json()["detail"]
    assert db.added == []


def test_musicxml_check_does_not_resolve_external_entities(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    content = (
        f'<!DOCTYPE score [<!ENTITY leak SYSTEM "file://{secret}">]>'
        "<score><part>&leak;</part></score>"
    ).encode()

    events = song_tabs._parse_events(io.BytesIO(content))
    for _event in events:
        pass
    part = events.root.find("part")

    assert part is not None
    assert "secret" not in (part.text or "")
    assert b"secret" not in song_tabs.etree.tostring(part)


def test_upload_rejects_a_large_file(monkeypatch):
    monkeypatch.setattr("app.api.tabs.MAX_TAB_BYTES", 8)
    db = _Session([_ScalarResult(SONG_ID)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"123456789", "application/octet-stream")},
    )

    assert response.status_code == 413
    assert db.added == []


def test_upload_rejects_a_long_filename():
    db = _Session([_ScalarResult(SONG_ID)])

    response = _call(
        db,
        "POST",
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": (f"{'a' * 513}.gp5", b"GP5", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert "file name is too long" in response.json()["detail"].lower()
    assert db.added == []


def test_set_default_clears_the_previous_default():
    tab = _tab(is_default=False)
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(tab), _ScalarResult(None)])

    response = _call(
        db,
        "PATCH",
        f"/api/songs/{SONG_ID}/tabs/{tab.id}",
        json={"is_default": True},
    )

    assert response.status_code == 200
    assert response.json()["is_default"] is True
    assert tab.is_default is True
    assert len(db.executed) == 3
    update_sql = str(db.executed[2])
    assert "is_default" in update_sql
    assert "song_tabs.song_id" in update_sql


def test_cannot_unset_the_default_tab():
    tab = _tab(is_default=True)
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(tab)])

    response = _call(
        db,
        "PATCH",
        f"/api/songs/{SONG_ID}/tabs/{tab.id}",
        json={"is_default": False},
    )

    assert response.status_code == 400
    assert tab.is_default is True


def test_delete_default_promotes_the_oldest_remaining_tab():
    tab = _tab(is_default=True)
    replacement = _tab(song_id=SONG_ID)
    db = _Session(
        [_ScalarResult(SONG_ID), _ScalarResult(tab), _ScalarResult(replacement)]
    )

    response = _call(db, "DELETE", f"/api/songs/{SONG_ID}/tabs/{tab.id}")

    assert response.status_code == 200
    assert tab in db.deleted
    assert replacement.is_default is True
    replacement_sql = str(db.executed[2])
    assert "ORDER BY song_tabs.created_at" in replacement_sql
    assert "song_tabs.song_id" in replacement_sql


def test_download_returns_the_original_file():
    tab = _tab(filename="Riff in G.gp5")
    db = _Session([_ScalarResult(tab)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{tab.id}/file")

    assert response.status_code == 200
    assert response.content == b"GP5data"
    assert "Riff in G.gp5" in response.headers["content-disposition"]


@pytest.mark.parametrize("filename", ["song.mid", "Song.MIDI"])
def test_upload_accepts_a_midi_file(filename):
    content = two_track_midi()

    db, response = _upload(filename, content)

    assert response.status_code == 201
    assert response.json()["format"] == "midi"
    # The original MIDI bytes are stored, not the converted score.
    assert db.added[0].content == content


def test_upload_rejects_a_mid_file_that_is_not_midi():
    db, response = _upload("song.mid", b"GP5data")

    assert response.status_code == 400
    assert "not a readable MIDI file" in response.json()["detail"]
    assert db.added == []


def test_upload_rejects_a_midi_file_over_the_conversion_limit(monkeypatch):
    content = two_track_midi()
    monkeypatch.setattr(midi_score, "MAX_MIDI_BYTES", len(content) - 1)

    db, response = _upload("song.mid", content)

    assert response.status_code == 400
    assert "too large to convert" in response.json()["detail"]
    assert db.added == []


def test_score_of_a_midi_tab_is_converted_musicxml():
    content = two_track_midi()
    tab = _tab(filename="Waltz.mid", format="midi", content=content)
    db = _Session([_ScalarResult(tab)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{tab.id}/score")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.recordare.musicxml+xml"
    )
    assert b"<score-partwise" in response.content
    assert b"<work-title>Waltz</work-title>" in response.content


def test_download_of_a_midi_tab_returns_the_original_file():
    content = two_track_midi()
    tab = _tab(filename="Waltz.mid", format="midi", content=content)
    db = _Session([_ScalarResult(tab)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{tab.id}/file")

    assert response.status_code == 200
    assert response.content == content


def test_score_of_other_formats_is_the_original_file():
    tab = _tab()
    db = _Session([_ScalarResult(tab)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{tab.id}/score")

    assert response.status_code == 200
    assert response.content == b"GP5data"


def test_score_of_a_stored_midi_that_cannot_be_converted_is_422():
    tab = _tab(filename="broken.mid", format="midi", content=b"not midi")
    db = _Session([_ScalarResult(tab)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{tab.id}/score")

    assert response.status_code == 422
    assert "cannot be played" in response.json()["detail"]


def test_score_of_a_missing_tab_is_404():
    db = _Session([_ScalarResult(None)])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs/{uuid4()}/score")

    assert response.status_code == 404


def test_tab_from_another_song_is_404():
    db = _Session([_ScalarResult(SONG_ID), _ScalarResult(None)])

    response = _call(db, "DELETE", f"/api/songs/{SONG_ID}/tabs/{uuid4()}")

    assert response.status_code == 404
    lookup_sql = str(db.executed[1])
    assert "song_tabs.song_id" in lookup_sql
    assert "song_tabs.id" in lookup_sql


def test_delete_song_marks_it_deleted_and_keeps_its_row():
    now = datetime.now(UTC)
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
    db = _Session([_ScalarResult(song)])

    response = _call(db, "DELETE", f"/api/songs/{SONG_ID}")

    assert response.status_code == 204
    assert song.deleted_at is not None
    assert song not in db.deleted


def test_song_tab_foreign_key_cascades():
    foreign_keys = list(SongTab.__table__.c.song_id.foreign_keys)
    assert len(foreign_keys) == 1
    assert foreign_keys[0].ondelete == "CASCADE"


def test_list_tabs_defers_file_bytes():
    db = _Session([_ScalarResult(SONG_ID), _ListResult([])])

    response = _call(db, "GET", f"/api/songs/{SONG_ID}/tabs")

    assert response.status_code == 200
    assert response.json() == []
    assert "song_tabs.content" not in str(db.executed[1])


def test_tabs_require_auth():
    response = TestClient(app).get(f"/api/songs/{SONG_ID}/tabs")

    assert response.status_code == 401


def test_tab_score_requires_auth():
    response = TestClient(app).get(f"/api/songs/{SONG_ID}/tabs/{uuid4()}/score")

    assert response.status_code == 401


def test_tab_upload_requires_auth_before_the_body_is_parsed():
    response = TestClient(app).post(
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"GP5data", "application/octet-stream")},
    )

    assert response.status_code == 401


def test_tab_upload_length_guard():
    assert not upload_is_too_large(None, MAX_TAB_BYTES)
    assert not upload_is_too_large(str(MAX_TAB_BYTES + 100), MAX_TAB_BYTES)
    assert upload_is_too_large(str(MAX_TAB_BYTES + 1024 * 1024 + 1), MAX_TAB_BYTES)
    assert upload_is_too_large("not-a-number", MAX_TAB_BYTES)


def test_upload_rejects_a_nul_filename():
    db = _Session([_ScalarResult(SONG_ID)])
    file = UploadFile(file=io.BytesIO(b"GP5"), filename="bad\x00.gp5")

    with pytest.raises(HTTPException) as error:
        asyncio.run(upload_tab(SONG_ID, file=file, db=db))

    assert error.value.status_code == 400
    assert "invalid characters" in error.value.detail.lower()
    assert db.added == []


def test_tab_upload_rejects_a_chunked_body_without_content_length():
    response = TestClient(app).post(
        f"/api/songs/{SONG_ID}/tabs",
        headers={"Authorization": f"Bearer {create_access_token()}"},
        content=iter([b"x"]),
    )

    assert response.status_code == 411


def test_tab_upload_keeps_cors_headers_on_early_errors():
    response = TestClient(app).post(
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"GP5data", "application/octet-stream")},
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_tab_upload_auth_guard_skips_the_multipart_parser(monkeypatch):
    parsed = []
    original = MultiPartParser.parse

    async def spy(self, *args, **kwargs):
        parsed.append(True)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(MultiPartParser, "parse", spy)

    response = TestClient(app).post(
        f"/api/songs/{SONG_ID}/tabs",
        files={"file": ("riff.gp5", b"GP5data", "application/octet-stream")},
    )

    assert response.status_code == 401
    assert parsed == []
