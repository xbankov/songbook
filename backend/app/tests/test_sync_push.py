"""Checks of the sync push that need no database (#71)."""

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.database import get_db
from app.main import app
from app.models.song import Song
from app.schemas.song import SongOut
from app.schemas.sync import (
    MAX_PUSH_BYTES,
    SyncMutationIn,
    SyncMutationResult,
    SyncOverwritten,
    SyncSongbook,
    SyncSongbookData,
    SyncSongData,
)
from app.services import sync_push
from app.services.auth import create_access_token
from app.services.sync_pull import CursorResetError
from app.services.sync_push import _Records
from fastapi.testclient import TestClient
from pydantic import ValidationError

SONG = {"title": "Song", "artist": "Artist", "body": "[G]la"}
SONGBOOK = {"name": "Book"}


def _entry(**fields) -> dict:
    return {"id": str(uuid4()), "song_id": str(uuid4()), **fields}


def _mutation(**fields) -> dict:
    return {
        "mutation_id": str(uuid4()),
        "type": "song",
        "op": "create",
        "id": str(uuid4()),
        "base_seq": None,
        "data": SONG,
        **fields,
    }


@pytest.fixture
def client():
    async def no_db():
        yield None

    app.dependency_overrides[get_db] = no_db
    try:
        yield TestClient(
            app, headers={"Authorization": f"Bearer {create_access_token()}"}
        )
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def no_push(monkeypatch):
    """Fails the test if the push reaches the service."""

    async def push_changes(db, push):
        msg = "the push should have been refused before applying"
        raise AssertionError(msg)

    monkeypatch.setattr("app.api.sync.push_changes", push_changes)


def test_push_requires_login():
    response = TestClient(app).post(
        "/api/sync/push", json={"cursor": None, "mutations": [_mutation()]}
    )
    assert response.status_code == 401


def test_more_than_100_mutations_answer_413(client, no_push):
    mutations = [_mutation() for _ in range(101)]

    response = client.post("/api/sync/push", json={"mutations": mutations})

    assert response.status_code == 413
    assert "at most 100 mutations" in response.json()["detail"]


def test_a_push_over_2_mib_answers_413_before_it_is_parsed(client, no_push):
    # Not valid JSON: a 422 would mean the body was parsed.
    body = b"{" + b" " * MAX_PUSH_BYTES

    response = client.post(
        "/api/sync/push", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413
    assert "at most 2 MiB" in response.json()["detail"]


def test_the_size_check_answers_401_without_login(no_push):
    body = b"{" + b" " * MAX_PUSH_BYTES

    response = TestClient(app).post("/api/sync/push", content=body)

    assert response.status_code == 401


def test_a_push_without_a_length_answers_411(client, no_push):
    def chunks():
        yield json.dumps({"mutations": []}).encode()

    response = client.post(
        "/api/sync/push",
        content=chunks(),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 411


def test_songbook_mutations_reach_the_push(client, monkeypatch):
    received = []

    async def push_changes(db, push):
        received.extend(push.mutations)
        return {"results": []}

    monkeypatch.setattr("app.api.sync.push_changes", push_changes)
    mutation = _mutation(type="songbook", data=SONGBOOK)

    response = client.post("/api/sync/push", json={"mutations": [mutation]})

    assert response.status_code == 200
    assert [str(m.mutation_id) for m in received] == [mutation["mutation_id"]]


@pytest.mark.parametrize(
    "change",
    [
        {"op": "replace"},
        {"type": "tag"},
        {"base_seq": -1},
        {"id": "not-a-uuid"},
        {"mutation_id": None},
    ],
)
def test_a_malformed_mutation_answers_422(client, no_push, change):
    response = client.post("/api/sync/push", json={"mutations": [_mutation(**change)]})
    assert response.status_code == 422


def test_a_cursor_reset_on_push_answers_410(client, monkeypatch):
    async def reset(db, push):
        msg = "The library was restored since the cursor was written."
        raise CursorResetError(msg)

    monkeypatch.setattr("app.api.sync.push_changes", reset)

    response = client.post(
        "/api/sync/push", json={"cursor": "old", "mutations": [_mutation()]}
    )

    assert response.status_code == 410
    assert response.json()["code"] == "cursor_reset"


def test_song_data_accepts_a_whole_song():
    data = SyncSongData.model_validate(
        {**SONG, "capo": 2, "key": "G", "metadata": {"bpm": 90}, "tags": ["camp"]}
    )
    assert (data.capo, data.key, data.tags) == (2, "G", ["camp"])


@pytest.mark.parametrize(
    "change",
    [
        {"title": " "},
        {"artist": ""},
        {"title": "x" * 513},
        {"key": "x" * 17},
        {"capo": 2**31},
        {"tags": ["x" * 129]},
        # Postgres text and JSONB cannot store NUL.
        {"title": "a\x00b"},
        {"artist": "a\x00"},
        {"key": "G\x00"},
        {"body": "[G]la\x00"},
        {"tags": ["camp\x00"]},
        {"metadata": {"note\x00": 1}},
        {"metadata": {"links": [{"url": "x\x00"}]}},
        # Server-owned fields of a pulled record.
        {"version": 3},
        {"updated_at": "2026-01-01T00:00:00Z"},
    ],
)
def test_song_data_refuses_bad_or_server_owned_fields(change):
    with pytest.raises(ValidationError):
        SyncSongData.model_validate({**SONG, **change})


def test_a_stored_result_reads_back_as_it_was_answered():
    # The push stores results as JSON and reads them back for a replay.
    now = datetime.now(UTC)
    song = SongOut(
        id=uuid4(),
        title="Web",
        artist="Artist",
        capo=0,
        key=None,
        body="[G]la",
        metadata={"bpm": 90},
        version=2,
        created_at=now,
        updated_at=now,
        tags=["camp"],
    )
    result = SyncMutationResult(
        mutation_id=uuid4(),
        status="applied",
        seq=7,
        overwritten=SyncOverwritten(deleted=False, data=song),
    )

    stored = json.loads(json.dumps(result.model_dump(mode="json")))

    assert SyncMutationResult.model_validate(stored) == result


def test_songbook_data_accepts_a_whole_songbook():
    entries = [_entry(transpose=-2, double_column=1, capo=3), _entry()]
    data = SyncSongbookData.model_validate(
        {
            **SONGBOOK,
            "subtitle": " ",
            "date": "2026-06-01",
            "chord_diagrams": "uncommon",
            "print_settings": {"paper_size": "A5", "font_size": None},
            "entries": entries,
        }
    )
    # Blank metadata is stored as null, as in the REST API.
    assert data.subtitle is None
    assert data.print_settings.paper_size == "A5"
    assert [str(entry.id) for entry in data.entries] == [e["id"] for e in entries]
    assert (data.entries[1].transpose, data.entries[1].capo) == (0, None)


@pytest.mark.parametrize(
    "change",
    [
        {"name": " "},
        {"name": "x" * 513},
        {"author": "x" * 257},
        {"chord_diagrams": "some"},
        {"print_settings": {"margin_mm": 1}},
        {"print_settings": {"unknown": True}},
        {"name": "Book\x00"},
        {"description": "a\x00"},
        {"entries": [_entry(transpose=12)]},
        {"entries": [_entry(double_column=2)]},
        {"entries": [_entry(capo=-1)]},
        {"entries": [_entry(sort_order=1)]},
        {"entries": [{"id": str(uuid4())}]},
        # Server-owned fields of a pulled record.
        {"has_cover_image": False},
        {"updated_at": "2026-01-01T00:00:00Z"},
    ],
)
def test_songbook_data_refuses_bad_or_server_owned_fields(change):
    with pytest.raises(ValidationError):
        SyncSongbookData.model_validate({**SONGBOOK, **change})


def test_songbook_data_refuses_a_repeated_entry_id():
    entry = _entry()

    with pytest.raises(ValidationError, match="repeat an entry id"):
        SyncSongbookData.model_validate({**SONGBOOK, "entries": [entry, entry]})


def test_a_stored_songbook_result_reads_back_as_it_was_answered():
    now = datetime.now(UTC)
    songbook = SyncSongbook(
        id=uuid4(),
        name="Web",
        description="",
        chord_diagrams="all",
        created_at=now,
        updated_at=now,
        entries=[
            {"id": uuid4(), "song_id": uuid4(), "transpose": 2, "double_column": 0}
        ],
    )
    result = SyncMutationResult(
        mutation_id=uuid4(),
        status="applied",
        seq=8,
        overwritten=SyncOverwritten(deleted=False, data=songbook),
    )

    stored = json.loads(json.dumps(result.model_dump(mode="json")))

    assert SyncMutationResult.model_validate(stored) == result


async def test_only_songs_the_push_created_and_kept_are_looked_up(monkeypatch):
    kept, deleted = Song(id=uuid4()), Song(id=uuid4(), deleted_at=datetime.now(UTC))
    records = _Records(has_cursor=True, songs={s.id: s for s in (kept, deleted)})
    looked_up: list[list[Song]] = []

    async def find(db, songs):
        looked_up.append(list(songs))

    monkeypatch.setattr(sync_push, "find_links_for_new_songs", find)

    await sync_push._find_spotify_links(None, records, [kept.id, deleted.id])

    assert looked_up == [[kept]]


@pytest.mark.parametrize(
    ("change", "status", "expected"),
    [
        ({}, "applied", True),
        ({}, "rejected", False),
        ({"op": "update", "base_seq": 1}, "applied", False),
        ({"type": "songbook", "data": SONGBOOK}, "applied", False),
    ],
)
def test_a_lookup_follows_only_an_applied_song_create(change, status, expected):
    mutation = SyncMutationIn.model_validate(_mutation(**change))
    result = SyncMutationResult(mutation_id=mutation.mutation_id, status=status)

    assert sync_push._created_song(mutation, result) is expected
