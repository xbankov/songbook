"""Bulk import of a Guitar Pro collection."""

import io
import zipfile
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from app.database import get_db
from app.main import app
from app.models.song import Song, SongTab, SongVersion
from app.services import tab_collection
from app.services.auth import create_access_token
from app.services.batch_import import BatchImportError, Upload
from app.services.song_tabs import MAX_TABS_PER_SONG, tab_checksum
from app.services.tab_collection import (
    DUPLICATE,
    MATCHED,
    NEW,
    REJECTED,
    UNREADABLE,
    collect_uploads,
    library_matches,
    plan,
    read_entries,
)
from app.tests.guitar_pro_files import binary_tab, gp7_tab, gpx_tab
from fastapi.testclient import TestClient

RIFF = binary_tab("Riff", "Band")
BALLAD = gp7_tab("Ballad", "Band")
SIX = gpx_tab("Six Strings", "Other Band")


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _entries(files: dict[str, bytes]):
    return read_entries(collect_uploads([(n, io.BytesIO(d)) for n, d in files.items()]))


def test_a_zip_is_read_in_place_of_the_archive():
    data = _zip({"tabs/riff.gp5": RIFF, "ballad.gp": BALLAD, "__MACOSX/x.gp5": b""})

    entries = _entries({"collection.zip": data, "six.gpx": SIX})

    assert [(e.filename, e.title, e.artist) for e in entries] == [
        ("riff.gp5", "Riff", "Band"),
        ("ballad.gp", "Ballad", "Band"),
        ("six.gpx", "Six Strings", "Other Band"),
    ]
    assert entries[0].checksum == tab_checksum(RIFF)


def test_the_title_falls_back_to_the_file_name():
    [entry] = _entries({"03 - Lonely_Road.gp": gp7_tab("", "")})

    assert (entry.title, entry.artist, entry.error) == ("Lonely Road", "Unknown", None)


def test_unreadable_and_unsupported_files_are_reported():
    entries = _entries(
        {
            "broken.gp5": b"not a tab",
            "notes.txt": b"hello",
            "empty.gp4": b"",
            "nested.zip": _zip({"a.gp5": RIFF}),
        }
    )

    assert entries[0].error.startswith("Could not read this Guitar Pro file")
    assert entries[1].error.startswith("Not a Guitar Pro file")
    assert entries[2].error == "The file is empty."
    # A zip inside the upload is unpacked, but not a zip inside that zip.
    assert entries[3].title == "Riff"


def test_musicxml_scores_are_not_part_of_a_guitar_pro_collection():
    score = b'<?xml version="1.0"?><score-partwise version="4.0"/>'
    entries = _entries({"song.musicxml": score, "song.xml": score})

    assert all(e.error.startswith("Not a Guitar Pro file") for e in entries)


def test_a_nested_zip_member_is_reported():
    [entry] = _entries({"c.zip": _zip({"inner.zip": _zip({"a.gp5": RIFF})})})

    assert entry.error.startswith("Not a Guitar Pro file")


def test_an_oversized_file_is_reported(monkeypatch):
    monkeypatch.setattr(tab_collection, "MAX_TAB_BYTES", 10)

    [loose, member] = _entries({"big.gp5": RIFF, "c.zip": _zip({"m.gp5": RIFF})})

    assert loose.error.startswith("File is too large")
    assert member.error.startswith("File is too large")


def test_too_many_files_are_refused(monkeypatch):
    monkeypatch.setattr(tab_collection, "MAX_COLLECTION_FILES", 2)

    with pytest.raises(BatchImportError, match="Too many files"):
        _entries({"a.gp5": RIFF, "b.gp5": RIFF, "c.gp5": RIFF})


def test_an_upload_too_large_once_unpacked_is_refused(monkeypatch):
    monkeypatch.setattr(tab_collection, "MAX_COLLECTION_UNPACKED_BYTES", len(RIFF))

    with pytest.raises(BatchImportError, match="once unpacked"):
        _entries({"c.zip": _zip({"a.gp5": RIFF, "b.gp5": RIFF})})


def test_an_unsafe_zip_path_is_refused():
    with pytest.raises(BatchImportError, match="unsafe path"):
        _entries({"c.zip": _zip({"../a.gp5": RIFF})})


def test_a_broken_zip_is_refused():
    with pytest.raises(BatchImportError, match="not a readable zip"):
        _entries({"c.zip": b"PK broken"})


def test_a_loose_file_name_is_cleaned():
    [upload] = collect_uploads([("C:\\tabs\\riff\x00.gp5", io.BytesIO(RIFF))])

    assert upload.name == "riff.gp5"


def _planned(entries, songs=(), tabs=None):
    plan(entries, library_matches(entries, list(songs)), tabs or {})
    return entries


def test_plan_matches_library_songs_by_title_and_artist():
    song_id = uuid4()
    older_id = uuid4()
    entries = _entries({"riff.gp5": RIFF, "ballad.gp": BALLAD})

    _planned(
        entries,
        [(older_id, " riff ", "BAND"), (song_id, "Riff", "Band")],
        {older_id: set()},
    )

    assert [e.status for e in entries] == [MATCHED, NEW]
    assert entries[0].song_id == older_id
    assert entries[1].song_id is None


def test_plan_marks_a_file_already_attached_as_duplicate():
    song_id = uuid4()
    entries = _entries({"riff.gp5": RIFF})

    _planned(entries, [(song_id, "Riff", "Band")], {song_id: {tab_checksum(RIFF)}})

    assert entries[0].status == DUPLICATE


def test_plan_groups_files_of_one_new_song():
    other_riff = binary_tab("Riff", "Band", "gp4")
    entries = _entries({"a.gp5": RIFF, "b.gp4": other_riff, "c.gp5": RIFF})

    _planned(entries)

    assert [e.status for e in entries] == [NEW, MATCHED, DUPLICATE]
    assert entries[1].same_as == 0


def test_plan_reports_unreadable_files():
    entries = _entries({"broken.gp5": b"junk"})

    _planned(entries)

    assert entries[0].status == UNREADABLE


def test_plan_rejects_a_tab_over_the_per_song_limit():
    song_id = uuid4()
    full = {f"{n:064x}" for n in range(MAX_TABS_PER_SONG)}
    entries = _entries({"riff.gp5": RIFF})

    _planned(entries, [(song_id, "Riff", "Band")], {song_id: full})

    assert entries[0].status == REJECTED
    assert "at most" in entries[0].error


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def scalars(self):
        return _Rows([row[0] for row in self.rows])


class _Session:
    """Answers the songs, lock and tabs queries of the import in order."""

    def __init__(self, songs=(), tabs=(), locked=None):
        self.songs = list(songs)
        self.tabs = list(tabs)
        self.locked = locked
        self.added: list = []
        self.statements: list[str] = []

    async def execute(self, statement, *args, **kwargs):
        sql = str(statement)
        self.statements.append(sql)
        if "FOR UPDATE" in sql:
            ids = self.locked if self.locked is not None else [s[0] for s in self.songs]
            return _Rows([(song_id,) for song_id in ids])
        if "song_tabs" in sql:
            return _Rows(self.tabs)
        return _Rows(self.songs)

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        now = datetime.now(timezone.utc)
        for obj in self.added:
            if obj.id is None:
                obj.id = uuid4()
            if isinstance(obj, Song):
                obj.created_at = obj.created_at or now


def _post(db, files, query=""):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        return TestClient(app).post(
            f"/api/songs/import/guitar-pro{query}",
            files=[
                ("files", (name, data, "application/octet-stream"))
                for name, data in files.items()
            ],
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()


def test_dry_run_reports_every_file_and_writes_nothing():
    song_id = uuid4()
    db = _Session(songs=[(song_id, "Riff", "Band")], tabs=[])
    collection = _zip(
        {
            "riff.gp5": RIFF,
            "riff-copy.gp5": RIFF,
            "ballad.gp": BALLAD,
            "broken.gpx": b"junk",
        }
    )

    response = _post(db, {"collection.zip": collection})

    assert response.status_code == 200
    entries = response.json()["entries"]
    assert [(e["filename"], e["status"]) for e in entries] == [
        ("riff.gp5", "matched"),
        ("riff-copy.gp5", "duplicate"),
        ("ballad.gp", "new"),
        ("broken.gpx", "unreadable"),
    ]
    assert entries[0]["song_id"] == str(song_id)
    assert entries[3]["error"].startswith("Could not read")
    assert db.added == []
    assert not any("FOR UPDATE" in sql for sql in db.statements)


def test_import_attaches_matches_and_creates_new_songs():
    song_id = uuid4()
    db = _Session(songs=[(song_id, "Riff", "Band")], tabs=[(song_id, "a" * 64)])
    second_ballad = binary_tab("Ballad", "Band", "gp3")

    response = _post(
        db,
        {"riff.gp5": RIFF, "ballad.gp": BALLAD, "ballad.gp3": second_ballad},
        "?dry_run=false",
    )

    assert response.status_code == 201
    data = response.json()
    assert data["skipped"] == []
    songs = [obj for obj in db.added if isinstance(obj, Song)]
    versions = [obj for obj in db.added if isinstance(obj, SongVersion)]
    tabs = [obj for obj in db.added if isinstance(obj, SongTab)]
    assert [(s.title, s.artist, s.body) for s in songs] == [("Ballad", "Band", "")]
    assert songs[0].metadata_ == {"imported_from": "ballad.gp"}
    assert versions[0].song_id == songs[0].id
    assert [(t.song_id, t.filename, t.is_default) for t in tabs] == [
        (song_id, "riff.gp5", False),
        (songs[0].id, "ballad.gp", True),
        (songs[0].id, "ballad.gp3", False),
    ]
    assert tabs[0].content == RIFF
    assert [i["new_song"] for i in data["imported"]] == [False, True, False]
    # The second Ballad file joins the song made in this import, not a library song.
    assert [i["existing_song"] for i in data["imported"]] == [True, False, False]
    assert any("FOR UPDATE" in sql for sql in db.statements)


def test_import_plans_only_the_selected_files():
    db = _Session()
    second_ballad = binary_tab("Ballad", "Band", "gp3")

    response = _post(
        db,
        {"ballad.gp": BALLAD, "ballad.gp3": second_ballad},
        "?dry_run=false&selected=1",
    )

    assert response.status_code == 201
    songs = [obj for obj in db.added if isinstance(obj, Song)]
    tabs = [obj for obj in db.added if isinstance(obj, SongTab)]
    assert len(songs) == 1
    assert [(t.filename, t.song_id, t.is_default) for t in tabs] == [
        ("ballad.gp3", songs[0].id, True)
    ]


def test_import_skips_unreadable_and_duplicate_files_with_a_reason():
    song_id = uuid4()
    db = _Session(
        songs=[(song_id, "Riff", "Band")], tabs=[(song_id, tab_checksum(RIFF))]
    )

    response = _post(db, {"riff.gp5": RIFF, "broken.gp5": b"junk"}, "?dry_run=false")

    assert response.status_code == 201
    data = response.json()
    assert data["imported"] == []
    assert data["skipped"][0] == {
        "index": 0,
        "reason": "This file is already attached to the song.",
    }
    assert data["skipped"][1]["reason"].startswith("Could not read")
    assert db.added == []


def test_import_creates_a_song_when_the_match_was_deleted_meanwhile():
    song_id = uuid4()
    db = _Session(songs=[(song_id, "Riff", "Band")], locked=[])

    response = _post(db, {"riff.gp5": RIFF}, "?dry_run=false")

    assert response.status_code == 201
    assert response.json()["imported"][0]["new_song"] is True


def test_a_bad_upload_is_a_400_with_the_reason():
    response = _post(_Session(), {"c.zip": b"PK broken"})

    assert response.status_code == 400
    assert "not a readable zip" in response.json()["detail"]


def test_a_malformed_selection_is_a_400():
    response = _post(_Session(), {"riff.gp5": RIFF}, "?dry_run=false&selected=x")

    assert response.status_code == 400


def test_the_import_needs_login():
    response = TestClient(app).post(
        "/api/songs/import/guitar-pro",
        files=[("files", ("riff.gp5", RIFF, "application/octet-stream"))],
    )

    assert response.status_code == 401


def test_an_upload_over_the_collection_limit_is_refused_early():
    response = TestClient(app).post(
        "/api/songs/import/guitar-pro",
        content=b"x",
        headers={
            "Authorization": f"Bearer {create_access_token()}",
            "Content-Length": str(tab_collection.MAX_COLLECTION_UPLOAD_BYTES * 2),
            "Content-Type": "multipart/form-data; boundary=x",
        },
    )

    assert response.status_code == 413
    assert "50 MB" in response.json()["detail"]
