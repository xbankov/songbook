"""Print settings stored per songbook."""

from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import export as export_api
from app.database import get_db
from app.main import app
from app.schemas.songbook import SongbookOut, SongbookPrintSettings
from app.services.auth import create_access_token
from app.tests.test_songbook_metadata import _put, _Result, _Session, _songbook


def test_update_songbook_stores_only_the_set_print_settings():
    songbook = _songbook()

    response = _put(
        songbook,
        {"print_settings": {"paper_size": "A5", "chord_color": "#AA0000"}},
    )

    assert response.status_code == 200
    assert songbook.print_settings == {"paper_size": "A5", "chord_color": "#AA0000"}
    body = response.json()["print_settings"]
    assert body["paper_size"] == "A5"
    assert body["font_size"] is None


def test_update_songbook_stores_switched_off_page_options():
    songbook = _songbook()

    response = _put(
        songbook,
        {
            "print_settings": {
                "page_numbers": False,
                "cover_page": False,
                "table_of_contents": False,
                "page_breaks": "keep_together",
                "section_labels": "hidden",
            }
        },
    )

    assert response.status_code == 200
    # False is a choice, not "unset", so it must be stored.
    assert songbook.print_settings == {
        "page_numbers": False,
        "cover_page": False,
        "table_of_contents": False,
        "page_breaks": "keep_together",
        "section_labels": "hidden",
    }


@pytest.mark.parametrize("orientation", [None, "portrait"])
def test_update_songbook_stores_booklet_printing_for_a5_portrait(orientation):
    songbook = _songbook()
    settings = {"paper_size": "A5", "orientation": orientation, "booklet": True}

    response = _put(songbook, {"print_settings": settings})

    assert response.status_code == 200
    assert songbook.print_settings["booklet"] is True
    assert response.json()["print_settings"]["booklet"] is True


def test_booklet_printing_off_is_allowed_on_any_paper():
    settings = SongbookPrintSettings(paper_size="Letter", booklet=False)

    assert settings.booklet is False


def test_update_songbook_stores_long_songs_on_a_left_page():
    songbook = _songbook()

    response = _put(songbook, {"print_settings": {"long_songs_start_left": True}})

    assert response.status_code == 200
    assert songbook.print_settings == {"long_songs_start_left": True}
    assert response.json()["print_settings"]["long_songs_start_left"] is True


def test_update_songbook_replaces_the_print_settings():
    songbook = _songbook(print_settings={"paper_size": "A5", "font_size": 12})

    response = _put(songbook, {"print_settings": {"orientation": "landscape"}})

    assert response.status_code == 200
    assert songbook.print_settings == {"orientation": "landscape"}


@pytest.mark.parametrize("payload", [None, {}, {"paper_size": None}])
def test_update_songbook_clears_print_settings(payload):
    songbook = _songbook(print_settings={"paper_size": "A5"})

    response = _put(songbook, {"print_settings": payload})

    assert response.status_code == 200
    assert songbook.print_settings is None


def test_update_songbook_without_print_settings_keeps_them():
    songbook = _songbook(print_settings={"paper_size": "A5"})

    response = _put(songbook, {"name": "Renamed"})

    assert response.status_code == 200
    assert songbook.print_settings == {"paper_size": "A5"}


@pytest.mark.parametrize(
    "settings",
    [
        {"paper_size": "A3"},
        {"orientation": "sideways"},
        {"margin_mm": 2},
        {"margin_mm": 41},
        {"font_size": 5},
        {"font_size": 25},
        {"chord_weight": "heavy"},
        {"chord_color": "red"},
        {"chord_color": "#123456; background: url(x)"},
        {"page_numbers": "maybe"},
        {"table_of_contents": [1]},
        {"cover_page": "yes please"},
        {"page_breaks": "never"},
        {"section_labels": "boxed"},
        {"default_columns": 3},
        {"default_columns": "two"},
        {"booklet": "yes"},
        {"long_songs_start_left": "left"},
        {"booklet": True},
        {"booklet": True, "paper_size": "A4"},
        {"booklet": True, "paper_size": "A5", "orientation": "landscape"},
        {"unknown": 1},
    ],
)
def test_update_songbook_rejects_bad_print_settings(settings):
    songbook = _songbook()

    response = _put(songbook, {"print_settings": settings})

    assert response.status_code == 422
    assert songbook.print_settings is None


def test_songbook_without_print_settings_returns_empty_settings():
    out = SongbookOut.model_validate(_songbook(print_settings=None))

    assert out.print_settings == SongbookPrintSettings()


def test_print_settings_schema_rejects_unknown_keys():
    with pytest.raises(ValidationError):
        SongbookPrintSettings.model_validate({"font": "Comic Sans"})


def _export_kwargs(monkeypatch, songbook) -> dict:
    captured: dict = {}

    async def fake_settings(_db):
        return SimpleNamespace(double_column=0, transpose=0)

    def fake_pdf(songs, settings, cover, **kwargs):
        captured.update(kwargs)
        return BytesIO(b"%PDF-1.4")

    monkeypatch.setattr(export_api, "get_global_settings", fake_settings)
    monkeypatch.setattr(export_api, "generate_songbook_pdf", fake_pdf)

    async def override_get_db():
        yield _Session(songbook)

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).get(
            f"/api/export/songbook/{songbook.id}/pdf",
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    return captured


def test_songbook_pdf_export_passes_the_songbook_print_settings(monkeypatch):
    songbook = _songbook(print_settings={"paper_size": "A5", "font_size": 12})

    captured = _export_kwargs(monkeypatch, songbook)

    assert captured["print_settings"] == SongbookPrintSettings(
        paper_size="A5", font_size=12
    )


def test_songbook_pdf_export_without_print_settings_passes_empty_settings(
    monkeypatch,
):
    captured = _export_kwargs(monkeypatch, _songbook(print_settings=None))

    assert captured["print_settings"] == SongbookPrintSettings()


class _AddSongSession:
    """Answers the songbook, song and last-entry lookups of adding a song."""

    def __init__(self, songbook):
        self.results = [songbook, SimpleNamespace(id=uuid4()), None]
        self.added: list = []

    async def execute(self, *args, **kwargs):
        return _Result(self.results.pop(0))

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        pass

    async def refresh(self, obj):
        obj.id = uuid4()
        obj.transpose = 0


def _add_song(songbook):
    session = _AddSongSession(songbook)

    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).post(
            f"/api/songbooks/{songbook.id}/songs",
            params={"song_id": str(uuid4())},
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 201
    return response.json()


@pytest.mark.parametrize(
    ("print_settings", "expected"),
    [
        (None, 0),
        ({"paper_size": "A5"}, 0),
        ({"default_columns": 1}, 0),
        ({"default_columns": 2}, 1),
    ],
)
def test_added_song_starts_with_the_songbook_default_columns(print_settings, expected):
    entry = _add_song(_songbook(print_settings=print_settings))

    assert entry["double_column"] == expected


def test_update_songbook_stores_default_columns():
    songbook = _songbook()

    response = _put(songbook, {"print_settings": {"default_columns": 2}})

    assert response.status_code == 200
    assert songbook.print_settings == {"default_columns": 2}
    assert response.json()["print_settings"]["default_columns"] == 2


def _get_presets(*, token: bool = True):
    headers = {"Authorization": f"Bearer {create_access_token()}"} if token else {}
    return TestClient(app).get("/api/songbooks/print-presets", headers=headers)


def test_print_presets_lists_the_built_in_layouts():
    response = _get_presets()

    assert response.status_code == 200
    presets = response.json()
    assert [preset["name"] for preset in presets] == [
        "Compact A4",
        "Campfire A5",
        "Large print",
    ]
    assert len({preset["id"] for preset in presets}) == 3


def test_print_presets_set_every_option():
    # A preset must not depend on the global settings, so no option is null.
    for preset in _get_presets().json():
        assert None not in preset["settings"].values(), preset["id"]


def test_print_presets_differ_in_paper_and_font_size():
    settings = {p["id"]: p["settings"] for p in _get_presets().json()}

    assert settings["campfire-a5"]["paper_size"] == "A5"
    assert settings["compact-a4"]["paper_size"] == "A4"
    assert settings["large-print"]["font_size"] > settings["compact-a4"]["font_size"]


def test_print_presets_can_be_saved_on_a_songbook():
    for preset in _get_presets().json():
        songbook = _songbook()

        response = _put(songbook, {"print_settings": preset["settings"]})

        assert response.status_code == 200, preset["id"]
        assert songbook.print_settings == preset["settings"]


def test_print_presets_require_login():
    assert _get_presets(token=False).status_code == 401
