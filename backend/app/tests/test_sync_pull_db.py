"""Database-backed checks of GET /api/sync/changes (#71)."""

import asyncio
import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from app.database import get_db
from app.main import app
from app.migrate import upgrade_database
from app.models.song import Song
from app.services.auth import create_access_token
from app.services.sync_changes import SYNC_LOCK_ID
from app.sync_epoch import rotate_epoch
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


@pytest.fixture
def session_factory():
    upgrade_database(DATABASE_URL)
    # NullPool: the tests and the client run in different event loops.
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    yield async_sessionmaker(engine, expire_on_commit=False)
    asyncio.run(engine.dispose())


@pytest.fixture
def client(session_factory):
    async def override_get_db():
        async with session_factory() as session:
            yield session
            await session.commit()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(
            app, headers={"Authorization": f"Bearer {create_access_token()}"}
        )
    finally:
        app.dependency_overrides.clear()


def _pull_all(client: TestClient, since: str | None = None, limit: int = 1000):
    """Every change after `since`, following pages, and the final cursor."""
    changes = []
    while True:
        params: dict = {"limit": limit}
        if since is not None:
            params["since"] = since
        response = client.get("/api/sync/changes", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        changes += page["changes"]
        since = page["cursor"]
        if not page["has_more"]:
            return changes, since


def _song_body(title: str) -> dict:
    return {"title": title, "artist": "Artist", "body": "[G]la", "tags": ["sync"]}


def _create_song(client: TestClient, title: str) -> str:
    response = client.post("/api/songs", json=_song_body(title))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_songbook(client: TestClient, song_ids: list[str]) -> str:
    response = client.post("/api/songbooks", json={"name": f"Book {uuid4()}"})
    assert response.status_code == 201, response.text
    book_id = response.json()["id"]
    for song_id in song_ids:
        added = client.post(
            f"/api/songbooks/{book_id}/songs", params={"song_id": song_id}
        )
        assert added.status_code == 201, added.text
    return book_id


def _by_id(changes: list[dict]) -> dict[str, dict]:
    return {change["id"]: change for change in changes}


def test_first_sync_returns_the_whole_library(client, session_factory):
    song_id = _create_song(client, f"First {uuid4()}")
    book_id = _create_songbook(client, [song_id])

    changes, cursor = _pull_all(client)

    found = _by_id(changes)
    song = found[song_id]
    assert song["type"] == "song" and song["op"] == "upsert"
    assert song["data"]["tags"] == ["sync"]
    assert song["data"]["body"] == "[G]la"
    book = found[book_id]
    assert book["type"] == "songbook"
    assert [entry["song_id"] for entry in book["data"]["entries"]] == [song_id]
    # One change per record, in seq order.
    assert len(found) == len(changes)
    seqs = [change["seq"] for change in changes]
    assert seqs == sorted(seqs)
    assert cursor


def test_pages_follow_each_other_without_gaps(client):
    _, cursor = _pull_all(client)
    ids = [_create_song(client, f"Page {index} {uuid4()}") for index in range(3)]

    first = client.get("/api/sync/changes", params={"since": cursor, "limit": 2})
    assert first.status_code == 200
    first_page = first.json()
    assert first_page["has_more"] is True
    second = client.get(
        "/api/sync/changes", params={"since": first_page["cursor"], "limit": 2}
    ).json()
    assert second["has_more"] is False

    pulled = [change["id"] for change in first_page["changes"] + second["changes"]]
    assert pulled == ids


def test_incremental_sync_returns_only_later_changes(client):
    unchanged = _create_song(client, f"Unchanged {uuid4()}")
    edited = _create_song(client, f"Edited {uuid4()}")
    _, cursor = _pull_all(client)

    response = client.put(f"/api/songs/{edited}", json={"title": "Edited again"})
    assert response.status_code == 200, response.text
    changes, next_cursor = _pull_all(client, cursor)

    assert [change["id"] for change in changes] == [edited]
    assert changes[0]["data"]["title"] == "Edited again"
    assert unchanged not in _by_id(changes)

    # Nothing changed since: an empty page and the same position.
    again, last_cursor = _pull_all(client, next_cursor)
    assert again == []
    assert last_cursor == next_cursor


def test_a_delete_reaches_other_clients_and_a_restore_brings_it_back(
    client, session_factory
):
    kept = _create_song(client, f"Kept {uuid4()}")
    removed = _create_song(client, f"Removed {uuid4()}")
    book_id = _create_songbook(client, [kept, removed])
    _, cursor = _pull_all(client)

    assert client.delete(f"/api/songs/{removed}").status_code == 204
    changes, after_delete = _pull_all(client, cursor)

    found = _by_id(changes)
    assert found[removed]["op"] == "delete"
    assert found[removed]["deleted_at"]
    assert "data" not in found[removed]
    # The songbook moves too: its entry for the deleted song is now hidden.
    entries = found[book_id]["data"]["entries"]
    assert [entry["song_id"] for entry in entries] == [kept]

    async def restore():
        async with session_factory() as db:
            (await db.get(Song, UUID(removed))).deleted_at = None
            await db.commit()

    asyncio.run(restore())
    changes, _ = _pull_all(client, after_delete)

    found = _by_id(changes)
    assert found[removed]["op"] == "upsert"
    entries = found[book_id]["data"]["entries"]
    assert [entry["song_id"] for entry in entries] == [kept, removed]


def test_a_deleted_songbook_is_sent_as_a_delete(client):
    book_id = _create_songbook(client, [])
    _, cursor = _pull_all(client)

    assert client.delete(f"/api/songbooks/{book_id}").status_code == 204
    changes, _ = _pull_all(client, cursor)

    assert [(c["type"], c["id"], c["op"]) for c in changes] == [
        ("songbook", book_id, "delete")
    ]


def test_a_cursor_from_before_a_restore_answers_410(client):
    _, cursor = _pull_all(client)

    # Every restore path writes a new epoch through this function.
    asyncio.run(rotate_epoch(DATABASE_URL))
    response = client.get("/api/sync/changes", params={"since": cursor})

    assert response.status_code == 410
    assert response.json()["code"] == "cursor_reset"
    # The client then syncs again from the start.
    changes, _ = _pull_all(client)
    assert changes


def test_an_unreadable_cursor_answers_410(client):
    response = client.get("/api/sync/changes", params={"since": "garbage"})
    assert response.status_code == 410
    assert response.json()["code"] == "cursor_reset"


def test_a_pull_waits_for_a_writer_that_holds_the_feed_lock(client, session_factory):
    _, cursor = _pull_all(client)
    now = datetime.now(timezone.utc)
    song = Song(
        id=uuid4(),
        title=f"Late {uuid4()}",
        artist="Artist",
        body="",
        metadata_={},
        created_at=now,
        updated_at=now,
    )

    async def run():
        async with session_factory() as writer:
            writer.add(song)
            # The flush takes the feed lock and a seq, but does not commit.
            await writer.flush()
            pull = asyncio.create_task(
                asyncio.to_thread(
                    client.get, "/api/sync/changes", params={"since": cursor}
                )
            )
            await asyncio.sleep(0.5)
            assert not pull.done()
            await writer.commit()
            return await asyncio.wait_for(pull, timeout=5)

    response = asyncio.run(run())

    # Had the pull not waited, it would have moved past the writer's seq
    # and this client would never see the song.
    assert str(song.id) in _by_id(response.json()["changes"])


def test_readers_do_not_wait_for_each_other(session_factory):
    async def run():
        async with session_factory() as first, session_factory() as second:
            for db in (first, second):
                await db.execute(
                    text("SELECT pg_advisory_xact_lock_shared(:key)"),
                    {"key": SYNC_LOCK_ID},
                )
            await first.rollback()
            await second.rollback()

    asyncio.run(asyncio.wait_for(run(), timeout=5))


def test_a_reorder_reaches_the_entry_list(client):
    songs = [_create_song(client, f"Order {index} {uuid4()}") for index in range(3)]
    book_id = _create_songbook(client, songs)
    changes, cursor = _pull_all(client)
    entry_ids = [entry["id"] for entry in _by_id(changes)[book_id]["data"]["entries"]]

    response = client.put(
        f"/api/songbooks/{book_id}/order",
        json={"entry_ids": list(reversed(entry_ids))},
    )
    assert response.status_code == 200, response.text
    changes, _ = _pull_all(client, cursor)

    entries = _by_id(changes)[book_id]["data"]["entries"]
    assert [entry["song_id"] for entry in entries] == list(reversed(songs))
