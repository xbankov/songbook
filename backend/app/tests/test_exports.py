from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

from app.api import export as export_api
from app.database import get_db
from app.main import app
from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.services.auth import create_access_token
from fastapi.testclient import TestClient


class _ListResult:
    def __init__(self, items):
        self.items = items

    def scalars(self):
        return self

    def all(self):
        return self.items


class _OneResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, results):
        self.results = results

    async def execute(self, *args, **kwargs):
        return self.results.pop(0)

    async def flush(self):
        pass

    async def refresh(self, obj):
        pass


def _song(title: str, body: str) -> Song:
    now = datetime.now(UTC)
    song = Song(
        id=uuid4(),
        title=title,
        artist="Artist",
        capo=0,
        key="G",
        body=body,
        metadata_={},
        version=1,
        created_at=now,
        updated_at=now,
    )
    song.tags = []
    return song


def test_selected_chordpro_export_keeps_selection_order():
    first = _song("First Song", "{title: First Song}\n[G]Hello")
    second = _song("Second Song", "{title: Second Song}\n[C]World")
    db = _Session(
        [
            _ListResult([second, first]),
            _OneResult(SimpleNamespace(transpose=0)),
        ]
    )

    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).post(
            "/api/songs/export/selected",
            json={"ids": [str(first.id), str(second.id)]},
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.text.index("First Song") < response.text.index("Second Song")
    assert "selected.cho" in response.headers["content-disposition"]


def test_songbook_pdf_uses_each_entry_column_setting(monkeypatch):
    now = datetime.now(UTC)
    songbook = Songbook(
        id=uuid4(),
        name="Book",
        description="",
        created_at=now,
        updated_at=now,
    )
    single = SongbookEntry(
        id=uuid4(),
        songbook_id=songbook.id,
        song_id=uuid4(),
        sort_order=0,
        transpose=0,
        double_column=0,
    )
    single.song = _song("Single", "{title: Single}\n[G]Hello")
    double = SongbookEntry(
        id=uuid4(),
        songbook_id=songbook.id,
        song_id=uuid4(),
        sort_order=1,
        transpose=0,
        double_column=1,
        capo=3,
    )
    double.song = _song("Double", "{title: Double}\n[C]World")
    songbook.entries = [single, double]
    db = _Session([_OneResult(songbook)])
    captured: dict = {}

    async def fake_settings(_db):
        return SimpleNamespace(double_column=1, transpose=0)

    def fake_pdf(songs, settings, cover, **kwargs):
        captured.update(kwargs)
        return BytesIO(b"%PDF-1.4")

    monkeypatch.setattr(export_api, "get_global_settings", fake_settings)
    monkeypatch.setattr(export_api, "generate_songbook_pdf", fake_pdf)

    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).get(
            f"/api/export/songbook/{songbook.id}/pdf",
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert [opts["double_column"] for opts in captured["per_song"]] == [False, True]
    assert [opts["capo"] for opts in captured["per_song"]] == [None, 3]


def _broken_weasyprint(monkeypatch):
    """Make importing WeasyPrint fail as it does without its system libs (#207)."""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "weasyprint" or name.startswith("weasyprint."):
            msg = "cannot load library 'libgobject-2.0-0'"
            raise OSError(msg)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def _pdf_settings():
    return SimpleNamespace(
        double_column=0, transpose=0, font="DejaVu Sans Mono", font_size=10
    )


def test_song_pdf_falls_back_when_weasyprint_libraries_are_missing(monkeypatch):
    from app.services.converters import song_model_from_row
    from app.services.pdf import generate_song_pdf

    _broken_weasyprint(monkeypatch)
    song = song_model_from_row(_song("Fallback", "[G]Hello world"))

    pdf = generate_song_pdf(song, settings=_pdf_settings()).getvalue()

    assert pdf.startswith(b"%PDF")


def test_songbook_pdfs_answer_503_when_weasyprint_libraries_are_missing(
    monkeypatch,
):
    now = datetime.now(UTC)
    song = _song("Broken", "[G]Hello")
    songbook = Songbook(
        id=uuid4(), name="Book", description="", created_at=now, updated_at=now
    )
    entry = SongbookEntry(
        id=uuid4(),
        songbook_id=songbook.id,
        song_id=song.id,
        sort_order=0,
        transpose=0,
        double_column=0,
    )
    entry.song = song
    songbook.entries = [entry]

    async def fake_settings(_db):
        return _pdf_settings()

    monkeypatch.setattr(export_api, "get_global_settings", fake_settings)
    _broken_weasyprint(monkeypatch)
    headers = {"Authorization": f"Bearer {create_access_token()}"}
    requests = [
        (
            _ListResult([song]),
            lambda client: client.post(
                "/api/export/selected/pdf",
                json={"ids": [str(song.id)]},
                headers=headers,
            ),
        ),
        (
            _OneResult(songbook),
            lambda client: client.get(
                f"/api/export/songbook/{songbook.id}/pdf", headers=headers
            ),
        ),
    ]
    for result, send in requests:
        db = _Session([result])

        async def override_get_db(db=db):
            yield db

        app.dependency_overrides[get_db] = override_get_db
        try:
            response = send(TestClient(app))
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 503
        assert response.json() == {
            "detail": "PDF rendering is unavailable on this server."
        }
