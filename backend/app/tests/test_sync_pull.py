"""Checks of the sync pull that need no database (#71)."""

import base64
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange
from app.services.auth import create_access_token
from app.services.sync_pull import (
    Cursor,
    CursorResetError,
    _change_out,
    check_cursor,
    decode_cursor,
    encode_cursor,
)

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def test_a_cursor_reads_back_as_written():
    cursor = Cursor(epoch=uuid4(), seq=12345)
    assert decode_cursor(encode_cursor(cursor)) == cursor


def test_a_cursor_at_the_largest_seq_reads_back():
    cursor = Cursor(epoch=uuid4(), seq=2**63 - 1)
    assert decode_cursor(encode_cursor(cursor)) == cursor


@pytest.mark.parametrize(
    "value",
    [
        "not base64!",
        _b64(b"no-separator"),
        _b64(b"not-a-uuid:5"),
        _b64(f"{uuid4().hex}:-1".encode()),
        _b64(f"{uuid4().hex}:five".encode()),
        _b64(f"{uuid4().hex}:1:2".encode()),
        _b64(b"\xff\xfe:1"),
        _b64(f"{uuid4().hex}:{2**63}".encode()),
        "A" * 129,
    ],
)
def test_an_unreadable_cursor_asks_for_a_reset(value):
    with pytest.raises(CursorResetError):
        decode_cursor(value)


def test_a_cursor_from_another_epoch_asks_for_a_reset():
    cursor = encode_cursor(Cursor(epoch=uuid4(), seq=3))
    with pytest.raises(CursorResetError):
        check_cursor(cursor, uuid4())


def test_no_cursor_starts_from_the_beginning():
    epoch = uuid4()
    assert check_cursor(None, epoch) == 0
    assert check_cursor("", epoch) == 0
    assert check_cursor(encode_cursor(Cursor(epoch=epoch, seq=7)), epoch) == 7


def _feed_row(entity_type: str, entity_id, *, deleted: bool = False) -> SyncChange:
    return SyncChange(
        entity_type=entity_type,
        entity_id=entity_id,
        seq=9,
        deleted=deleted,
        changed_at=NOW,
    )


def _song(**fields) -> Song:
    values = {
        "id": uuid4(),
        "title": "Song",
        "artist": "Artist",
        "capo": 2,
        "key": "G",
        "body": "[G]la",
        "metadata_": {"bpm": 90},
        "version": 3,
        "created_at": NOW,
        "updated_at": NOW,
        "deleted_at": None,
    }
    values.update(fields)
    song = Song(**values)
    song.tags = []
    return song


def test_a_live_song_is_sent_whole():
    song = _song()
    change = _change_out(_feed_row("song", song.id), song).model_dump(mode="json")
    assert change["op"] == "upsert"
    assert change["seq"] == 9
    assert change["data"]["metadata"] == {"bpm": 90}
    assert change["data"]["version"] == 3
    assert "deleted_at" not in change


def test_a_songbook_leaves_out_entries_of_deleted_songs():
    live, deleted = _song(), _song(deleted_at=NOW)
    book = Songbook(
        id=uuid4(),
        name="Book",
        description=None,
        chord_diagrams="all",
        print_settings=None,
        created_at=NOW,
        updated_at=NOW,
        deleted_at=None,
    )
    book.entries = [
        SongbookEntry(
            id=uuid4(),
            song_id=song.id,
            song=song,
            sort_order=order,
            transpose=1,
            double_column=0,
            capo=None,
        )
        for order, song in enumerate([deleted, live])
    ]

    change = _change_out(_feed_row("songbook", book.id), book).model_dump(mode="json")

    assert change["data"]["chord_diagrams"] == "all"
    assert [entry["song_id"] for entry in change["data"]["entries"]] == [str(live.id)]
    assert set(change["data"]["entries"][0]) == {
        "id",
        "song_id",
        "transpose",
        "double_column",
        "capo",
    }


def test_a_deleted_record_is_sent_with_its_delete_time():
    song = _song(deleted_at=NOW - timedelta(days=1))
    change = _change_out(_feed_row("song", song.id, deleted=True), song)
    assert change.model_dump(mode="json") == {
        "type": "song",
        "id": str(song.id),
        "op": "delete",
        "seq": 9,
        "deleted_at": "2026-01-01T03:04:05Z",
    }


def test_a_missing_record_is_sent_as_deleted(caplog):
    # A song removed before soft delete existed only has its feed row.
    gone = _change_out(_feed_row("song", uuid4(), deleted=True), None)
    assert gone.op == "delete"
    assert gone.deleted_at == NOW
    assert not caplog.records

    # A live feed row without its record is an inconsistency worth a log line.
    orphan = _change_out(_feed_row("songbook", uuid4()), None)
    assert orphan.op == "delete"
    assert "has no record" in caplog.text


def test_pull_requires_login():
    response = TestClient(app).get("/api/sync/changes")
    assert response.status_code == 401


@pytest.mark.parametrize("limit", [0, 1001, "many"])
def test_pull_rejects_a_bad_limit(limit):
    async def no_db():
        yield None

    app.dependency_overrides[get_db] = no_db
    try:
        response = TestClient(
            app, headers={"Authorization": f"Bearer {create_access_token()}"}
        ).get("/api/sync/changes", params={"limit": limit})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 422


def test_a_cursor_reset_logs_its_reason_but_sends_a_fixed_detail(monkeypatch, caplog):
    async def no_db():
        yield None

    async def reset(db, since, limit):
        msg = "The library was restored since the cursor was written."
        raise CursorResetError(msg)

    monkeypatch.setattr("app.api.sync.pull_changes", reset)
    app.dependency_overrides[get_db] = no_db
    try:
        with caplog.at_level("INFO", logger="app.api.sync"):
            response = TestClient(
                app, headers={"Authorization": f"Bearer {create_access_token()}"}
            ).get("/api/sync/changes", params={"since": "x"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 410
    assert response.json() == {
        "detail": "Cursor is no longer valid. "
        "Drop the cursor and sync again from the start.",
        "code": "cursor_reset",
    }
    assert "The library was restored" in caplog.text
