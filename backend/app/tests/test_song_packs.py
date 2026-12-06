"""Song pack definitions, download and import (#253).

Every pack in these tests is synthetic: no real collection is downloaded or
stored in the repository.
"""

import json

import pytest
from app.services import song_packs
from app.services.song_packs import PackError, get_pack, load_packs


def _definition(**overrides) -> dict:
    values = {
        "id": "test-pack",
        "name": "Test pack",
        "url": "https://example.org/songs.zip",
        "format": "zip",
        "parser": "batch",
        "licence": "Synthetic songs written for the tests.",
        "size_bytes": 10_000,
    }
    values.update(overrides)
    return values


def _write(directory, values: dict, name: str | None = None) -> None:
    (directory / f"{name or values['id']}.json").write_text(json.dumps(values))


def test_definitions_load_by_id(tmp_path):
    _write(tmp_path, _definition())
    _write(tmp_path, _definition(id="other", name="Other"))

    packs = load_packs(tmp_path)

    assert list(packs) == ["other", "test-pack"]
    assert packs["test-pack"].name == "Test pack"
    assert packs["test-pack"].sha256 is None


def test_the_repository_definitions_are_valid():
    for pack in load_packs().values():
        assert pack.licence


def test_an_id_that_does_not_match_the_file_name_is_rejected(tmp_path):
    _write(tmp_path, _definition(), name="renamed")

    with pytest.raises(PackError, match="must match the file name"):
        load_packs(tmp_path)


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "ftp://example.org/songs.zip"},
        {"url": "file:///etc/passwd"},
        {"url": "https://example.org/a b.zip"},
        {"format": "rar"},
        {"parser": "pdf"},
        {"licence": "   "},
        {"size_bytes": 0},
        {"sha256": "abc"},
        {"id": "Bad_Id"},
        {"unknown": "field"},
    ],
)
def test_an_invalid_definition_names_the_file(tmp_path, overrides):
    _write(tmp_path, _definition(**overrides), name="test-pack")

    with pytest.raises(PackError, match="Invalid pack definition test-pack.json"):
        load_packs(tmp_path)


def test_a_definition_that_is_not_json_names_the_file(tmp_path):
    (tmp_path / "broken.json").write_text("{")

    with pytest.raises(PackError, match="Cannot read the pack definition broken.json"):
        load_packs(tmp_path)


def test_an_unknown_pack_lists_the_available_ones(tmp_path):
    _write(tmp_path, _definition())

    with pytest.raises(PackError, match="available: test-pack"):
        get_pack("missing", tmp_path)


def test_definitions_dir_ships_with_the_app():
    assert song_packs.DEFINITIONS_DIR.is_dir()
