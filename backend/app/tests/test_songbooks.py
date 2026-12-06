from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.database import get_db
from app.main import app
from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.services.auth import create_access_token
from fastapi.testclient import TestClient


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, songbook: Songbook | None = None, results: list | None = None):
        self.results = results if results is not None else [songbook]

    async def execute(self, *args, **kwargs):
        return _Result(self.results.pop(0))

    async def flush(self):
        pass

    async def refresh(self, obj):
        pass


def test_reorder_songbook_assigns_consecutive_positions():
    now = datetime.now(timezone.utc)
    songbook = Songbook(
        id=uuid4(),
        name="Book",
        description="",
        created_at=now,
        updated_at=now,
    )
    first = SongbookEntry(
        id=uuid4(),
        songbook_id=songbook.id,
        song_id=uuid4(),
        sort_order=0,
        transpose=0,
        double_column=0,
    )
    second = SongbookEntry(
        id=uuid4(),
        songbook_id=songbook.id,
        song_id=uuid4(),
        sort_order=1,
        transpose=0,
        double_column=0,
    )
    songbook.entries = [first, second]
    db = _Session(songbook)

    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).put(
            f"/api/songbooks/{songbook.id}/order",
            json={"entry_ids": [str(second.id), str(first.id)]},
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    positions = {
        entry["id"]: entry["sort_order"] for entry in response.json()["entries"]
    }
    assert positions[str(second.id)] == 0
    assert positions[str(first.id)] == 1


def test_songbook_chordpro_export_contains_entry_song():
    now = datetime.now(timezone.utc)
    songbook = Songbook(
        id=uuid4(),
        name="Book",
        description="",
        created_at=now,
        updated_at=now,
    )
    song = Song(
        id=uuid4(),
        title="Exported Song",
        artist="Artist",
        capo=0,
        key="G",
        body="{title: Exported Song}\n{artist: Artist}\n[G]Hello",
        metadata_={},
        version=1,
        created_at=now,
        updated_at=now,
    )
    song.tags = []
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
    db = _Session(results=[songbook, SimpleNamespace(transpose=0)])

    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).get(
            f"/api/export/songbook/{songbook.id}/chordpro",
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert "Exported Song" in response.text
    assert "[G]Hello" in response.text
    assert ".cho" in response.headers["content-disposition"]


class _EntrySession(_Session):
    """Session for the entry update route, which also loads the songbook."""

    def __init__(self, entry: SongbookEntry):
        super().__init__(results=[entry])

    async def get(self, model, key):
        return None


def _entry(capo: int | None = None) -> SongbookEntry:
    return SongbookEntry(
        id=uuid4(),
        songbook_id=uuid4(),
        song_id=uuid4(),
        sort_order=0,
        transpose=0,
        double_column=0,
        capo=capo,
    )


def _put_entry(entry: SongbookEntry, payload: dict):
    db = _EntrySession(entry)

    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        return TestClient(app).put(
            f"/api/songbooks/{entry.songbook_id}/songs/{entry.id}",
            json=payload,
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()


def test_entry_capo_can_be_set_without_touching_other_fields():
    entry = _entry()
    entry.transpose = 3

    response = _put_entry(entry, {"capo": 2})

    assert response.status_code == 200
    assert response.json()["capo"] == 2
    assert entry.capo == 2
    assert entry.transpose == 3


def test_entry_capo_null_follows_the_song_again():
    entry = _entry(capo=4)

    response = _put_entry(entry, {"capo": None})

    assert response.status_code == 200
    assert response.json()["capo"] is None
    assert entry.capo is None


def test_entry_capo_is_kept_when_other_fields_change():
    entry = _entry(capo=4)

    response = _put_entry(entry, {"transpose": 1})

    assert response.status_code == 200
    assert entry.capo == 4


def test_entry_capo_out_of_range_is_rejected():
    for capo in (-1, 12):
        entry = _entry(capo=1)

        response = _put_entry(entry, {"capo": capo})

        assert response.status_code == 422
        assert entry.capo == 1
