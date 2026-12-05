"""Title, artist, capo and key live in song fields, not in the body (#37).

A pasted body may still carry {title}/{artist}/{capo}/{key}; saving moves them
into the fields and strips them from the body.
"""

from datetime import datetime, timezone
from uuid import uuid4

from app.database import get_db
from app.main import app
from app.models.song import Song, SongVersion
from app.services.auth import create_access_token
from app.services.converters import (
    absorb_chordpro_metadata,
    chordpro_body,
    ensure_chordpro_metadata,
    song_model_from_fields,
    split_chordpro_metadata,
    transpose_chordpro_body,
)
from app.services.music_theory import SongModel
from fastapi.testclient import TestClient

CLEAN_BODY = "{start_of_verse}\n[G]Hello [C]world\n{end_of_verse}"

TAGGED_BODY = "\n".join(
    [
        "{title: Old Title}",
        "{artist: Old Artist}",
        "{capo: 3}",
        "{key: G}",
        "{start_of_verse}",
        "[G]Hello [C]world",
        "{end_of_verse}",
    ]
)


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return self.value


class _Session:
    def __init__(self, results: list | None = None):
        self.results = results or []
        self.added: list = []

    async def execute(self, *args, **kwargs):
        return _Result(self.results.pop(0))

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        now = datetime.now(timezone.utc)
        for obj in self.added:
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now
            if isinstance(obj, Song) and obj.updated_at is None:
                obj.updated_at = now
            if isinstance(obj, Song) and obj.version is None:
                obj.version = 1

    async def refresh(self, obj):
        pass


def _song(**overrides) -> Song:
    now = datetime.now(timezone.utc)
    values = dict(
        id=uuid4(),
        title="New Title",
        artist="New Artist",
        capo=0,
        key="G",
        body=CLEAN_BODY,
        metadata_={},
        version=1,
        created_at=now,
        updated_at=now,
    )
    values.update(overrides)
    song = Song(**values)
    song.tags = []
    return song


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


def test_analyze_returns_key_and_evidence():
    song = _song(body="[C]a [C]b [F]c [G]d [Am]e")

    response = _call(_Session([song]), "GET", f"/api/songs/{song.id}/analyze")

    assert response.status_code == 200
    analysis = response.json()
    assert analysis["suggested_key"] == "C"
    assert analysis["confidence"] == 100
    assert analysis["method"] == "diatonic chord match"
    assert analysis["key_type"] == "major"
    assert analysis["chord_count"] == 5
    assert analysis["chords"][0] == {"name": "C", "count": 2, "in_key": True}
    assert "Am" in analysis["key_chords"]


def test_analyze_without_chords_returns_empty_evidence():
    song = _song(body="just words")

    response = _call(_Session([song]), "GET", f"/api/songs/{song.id}/analyze")

    assert response.status_code == 200
    assert response.json() == {
        "suggested_key": None,
        "confidence": None,
        "method": None,
        "key_type": None,
        "chord_count": 0,
        "key_chords": [],
        "chords": [],
    }


def test_split_removes_metadata_lines_and_keeps_other_directives():
    body = "\n".join(
        [
            "{ Title : Song }",
            "{ARTIST: Band}",
            "",
            "{comment: intro}",
            "{start_of_chorus}",
            "[G]La",
            "{end_of_chorus}",
        ]
    )

    clean, values = split_chordpro_metadata(body)

    assert values == {"title": "Song", "artist": "Band"}
    assert clean == "{comment: intro}\n{start_of_chorus}\n[G]La\n{end_of_chorus}"


def test_absorb_keeps_provided_fields_and_fills_missing_ones():
    clean, fields = absorb_chordpro_metadata(
        TAGGED_BODY, {"title": "Mine", "artist": None, "capo": None, "key": None}
    )

    assert "{" + "title" not in clean
    assert fields == {"title": "Mine", "artist": "Old Artist", "capo": 3, "key": "G"}


def test_absorb_ignores_an_invalid_capo_tag():
    _, fields = absorb_chordpro_metadata("{capo: two}\n[G]La", {"capo": None})

    assert fields == {"capo": None}


def test_song_model_uses_the_song_fields():
    model = song_model_from_fields(CLEAN_BODY, "New Title", "New Artist", 2, "A")

    assert (model.title, model.artist) == ("New Title", "New Artist")
    assert (model.capo, model.key) == (2, "A")
    assert model.sections


def test_ensure_metadata_writes_each_tag_once_from_the_fields():
    out = ensure_chordpro_metadata(TAGGED_BODY, "New Title", "New Artist", 0, "A")

    assert out.splitlines()[:3] == [
        "{title: New Title}",
        "{artist: New Artist}",
        "{key: A}",
    ]
    assert "Old" not in out
    assert out.count("{key:") == 1


def test_create_strips_tags_and_uses_them_only_for_missing_fields():
    db = _Session()

    response = _call(
        db,
        "POST",
        "/api/songs",
        json={"title": "Typed Title", "artist": "", "body": TAGGED_BODY},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Typed Title"
    assert data["artist"] == "Old Artist"
    assert (data["capo"], data["key"]) == (3, "G")
    assert data["body"] == "{start_of_verse}\n[G]Hello [C]world\n{end_of_verse}"


def test_create_stores_the_sent_metadata():
    db = _Session()
    metadata = {"youtube_url": "https://youtu.be/abc", "notes": "Píseň"}

    created = _call(
        db,
        "POST",
        "/api/songs",
        json={"title": "Song", "body": CLEAN_BODY, "metadata_": metadata},
    )

    assert created.status_code == 201
    assert created.json()["metadata"] == metadata
    song = next(obj for obj in db.added if isinstance(obj, Song))
    fetched = _call(_Session([song]), "GET", f"/api/songs/{song.id}")
    assert fetched.status_code == 200
    assert fetched.json()["metadata"] == metadata


def test_create_without_metadata_stores_an_empty_dict():
    db = _Session()

    response = _call(db, "POST", "/api/songs", json={"title": "Song"})

    assert response.status_code == 201
    assert response.json()["metadata"] == {}
    song = next(obj for obj in db.added if isinstance(obj, Song))
    assert song.metadata_ == {}


def test_update_strips_tags_and_keeps_the_sent_fields():
    song = _song()
    db = _Session([song])

    response = _call(
        db,
        "PUT",
        f"/api/songs/{song.id}",
        json={
            "title": "Renamed",
            "artist": "New Artist",
            "capo": 0,
            "body": TAGGED_BODY,
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert (data["title"], data["artist"], data["capo"]) == ("Renamed", "New Artist", 0)
    # The request left the key out, so the stored key stays.
    assert data["key"] == "G"
    assert "{title" not in data["body"] and "{key" not in data["body"]
    version = next(obj for obj in db.added if isinstance(obj, SongVersion))
    assert version.title == "Renamed" and version.body == data["body"]


def test_bulk_export_chordpro_uses_the_song_fields():
    db = _Session([[_song()]])

    response = _call(db, "GET", "/api/songs/export/bulk?format=chordpro")

    assert response.status_code == 200
    assert "{title: New Title}" in response.text
    assert "{artist: New Artist}" in response.text


def test_bulk_export_text_uses_the_song_fields():
    db = _Session([[_song()]])

    response = _call(db, "GET", "/api/songs/export/bulk?format=text")

    assert response.status_code == 200
    assert response.text.startswith("New Title - New Artist")


def test_transpose_updates_the_key_field_and_keeps_tags_out_of_the_body():
    song = _song(body="[G]Hello [C]world", key="G")
    db = _Session([song])

    response = _call(db, "GET", f"/api/songs/{song.id}/transpose?interval=2")

    assert response.status_code == 200
    data = response.json()
    assert data["key"] == "A"
    assert "[A]Hello" in data["body"] and "[D]world" in data["body"]
    assert "{" not in data["body"]


def test_update_with_only_a_body_keeps_the_stored_fields():
    song = _song(capo=2, key="D")
    db = _Session([song])

    response = _call(db, "PUT", f"/api/songs/{song.id}", json={"body": TAGGED_BODY})

    assert response.status_code == 200
    data = response.json()
    assert (data["title"], data["artist"]) == ("New Title", "New Artist")
    assert (data["capo"], data["key"]) == (2, "D")
    assert "{title" not in data["body"]


def test_update_fills_only_unset_stored_fields_from_body_tags():
    song = _song(artist="Unknown", key=None)
    db = _Session([song])

    response = _call(db, "PUT", f"/api/songs/{song.id}", json={"body": TAGGED_BODY})

    assert response.status_code == 200
    data = response.json()
    assert (data["title"], data["artist"], data["key"]) == (
        "New Title",
        "Old Artist",
        "G",
    )
    assert data["capo"] == 0


def test_transpose_keeps_other_directives():
    body = "{comment: Slow intro}\n{tempo: 90}\n[G]Hello [C]world"
    song = _song(body=body, key="G")
    db = _Session([song])

    response = _call(db, "GET", f"/api/songs/{song.id}/transpose?interval=2")

    assert response.status_code == 200
    data = response.json()
    assert data["key"] == "A"
    assert data["body"] == "{comment: Slow intro}\n{tempo: 90}\n[A]Hello [D]world"


def test_transpose_chordpro_body_keeps_comments():
    out = transpose_chordpro_body("{comment: [G] intro}\n[G]La", 2)

    assert out == "{comment: [A] intro}\n[A]La"


def test_split_keeps_a_mid_song_key_change():
    body = "{title: Song}\n{key: G}\n[G]First verse\n\n{key: A}\n[A]Last verse"

    clean, values = split_chordpro_metadata(body)

    assert values == {"title": "Song", "key": "G"}
    assert clean == "[G]First verse\n\n{key: A}\n[A]Last verse"


def test_split_stops_at_the_first_section():
    clean, values = split_chordpro_metadata(
        "{title: Song}\n{start_of_verse}\n{key: A}\n[A]La\n{end_of_verse}"
    )

    assert values == {"title": "Song"}
    assert clean == "{start_of_verse}\n{key: A}\n[A]La\n{end_of_verse}"


def test_split_keeps_tags_whose_values_do_not_fit_the_fields():
    body = "{capo: II}\n{key: G Mixolydian (modal)}\n{title: Song}\n[G]La"

    clean, values = split_chordpro_metadata(body)

    assert values == {"title": "Song"}
    assert clean == "{capo: II}\n{key: G Mixolydian (modal)}\n[G]La"


def test_split_does_not_merge_two_directives_on_one_line():
    clean, values = split_chordpro_metadata("{title: A}{artist: B}\n[G]La")

    assert values == {}
    assert clean == "{title: A}{artist: B}\n[G]La"


def test_create_ignores_a_key_tag_too_long_for_the_column():
    db = _Session()

    response = _call(
        db,
        "POST",
        "/api/songs",
        json={"title": "Song", "body": "{key: G Mixolydian (modal)}\n[G]La"},
    )

    assert response.status_code == 201
    assert response.json()["key"] is None
    assert response.json()["body"].startswith("{key: G Mixolydian (modal)}")


def test_exports_do_not_fail_on_a_non_numeric_capo_in_an_old_body():
    song = _song(body="{capo: II}\n[G]Hello", capo=2)
    db = _Session([[song]])

    response = _call(db, "GET", "/api/songs/export/bulk?format=text")

    assert response.status_code == 200
    assert "Capo: 2" in response.text


def test_bulk_export_chordpro_keeps_other_directives():
    song = _song(body="{comment: Banjo kicks off}\n{tempo: 120}\n[G]Hello")
    db = _Session([[song]])

    response = _call(db, "GET", "/api/songs/export/bulk?format=chordpro")

    assert response.status_code == 200
    assert response.text.startswith("{title: New Title}\n{artist: New Artist}")
    assert "{comment: Banjo kicks off}" in response.text
    assert "{tempo: 120}" in response.text


def test_stored_body_keeps_starting_note_and_rhythm():
    song = SongModel.from_chordpro(
        "{title: T}\n{starting_note: G}\n{rhythm: boom-chick}\n[G]Hi"
    )

    body = chordpro_body(song)

    assert "{starting_note: G}" in body
    assert "{rhythm: boom-chick}" in body
    assert "[G]Hi" in body


def test_transpose_body_moves_starting_note():
    body = transpose_chordpro_body("{starting_note: G}\n[G]Hi", 2)

    assert body == "{starting_note: A}\n[A]Hi"
