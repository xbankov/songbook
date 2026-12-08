"""Print settings stored per songbook."""

import pytest
from app.schemas.songbook import SongbookOut, SongbookPrintSettings
from app.tests.test_songbook_metadata import _put, _songbook
from pydantic import ValidationError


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
