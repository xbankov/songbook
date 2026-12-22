"""Database-backed checks of POST /api/sync/push for songs (#71)."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from app.database import get_db
from app.main import app
from app.migrate import upgrade_database
from app.models.song import SongVersion
from app.services.auth import create_access_token
from app.sync_epoch import rotate_epoch
from fastapi.testclient import TestClient
from sqlalchemy import select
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


def _cursor(client: TestClient) -> str:
    """A current cursor: the end of the feed."""
    since = None
    while True:
        params: dict = {"limit": 1000}
        if since is not None:
            params["since"] = since
        response = client.get("/api/sync/changes", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        since = page["cursor"]
        if not page["has_more"]:
            return since


def _changes_after(client: TestClient, cursor: str) -> dict[str, dict]:
    response = client.get("/api/sync/changes", params={"since": cursor})
    assert response.status_code == 200, response.text
    return {change["id"]: change for change in response.json()["changes"]}


def _song(title: str = "Song", **fields) -> dict:
    return {"title": title, "artist": "Artist", "body": "[G]la", **fields}


def _mutation(op: str, song_id: str, base_seq: int | None = None, **fields) -> dict:
    return {
        "mutation_id": str(uuid4()),
        "type": "song",
        "op": op,
        "id": song_id,
        "base_seq": base_seq,
        "data": None if op == "delete" else _song(),
        **fields,
    }


def _push(client: TestClient, cursor: str | None, *mutations: dict) -> list[dict]:
    response = client.post(
        "/api/sync/push", json={"cursor": cursor, "mutations": list(mutations)}
    )
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert [r["mutation_id"] for r in results] == [m["mutation_id"] for m in mutations]
    return results


def _create(client: TestClient, cursor: str | None, title: str) -> tuple[str, int]:
    song_id = str(uuid4())
    [result] = _push(client, cursor, _mutation("create", song_id, data=_song(title)))
    assert result["status"] == "applied", result
    return song_id, result["seq"]


def _versions(session_factory, song_id: str) -> list[int]:
    async def go():
        async with session_factory() as db:
            rows = await db.execute(
                select(SongVersion.version)
                .where(SongVersion.song_id == UUID(song_id))
                .order_by(SongVersion.version)
            )
            return list(rows.scalars())

    return asyncio.run(go())


def test_a_pushed_create_reaches_the_feed_with_its_history(client, session_factory):
    cursor = _cursor(client)
    song_id = str(uuid4())
    data = _song(f"Created {uuid4()}", capo=2, key="G", tags=["camp", " camp "])
    data["metadata"] = {"bpm": 90}

    [result] = _push(client, None, _mutation("create", song_id, data=data))

    assert result["status"] == "applied"
    assert result["overwritten"] is None and result["error"] is None
    pulled = _changes_after(client, cursor)[song_id]
    assert pulled["seq"] == result["seq"]
    assert pulled["data"]["title"] == data["title"]
    assert (pulled["data"]["capo"], pulled["data"]["key"]) == (2, "G")
    assert pulled["data"]["metadata"] == {"bpm": 90}
    assert pulled["data"]["tags"] == ["camp"]
    assert pulled["data"]["version"] == 1
    assert _versions(session_factory, song_id) == [1]


def test_an_update_from_the_last_result_is_not_a_conflict(client, session_factory):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Mine")

    [result] = _push(
        client, cursor, _mutation("update", song_id, seq, data=_song("Mine, edited"))
    )

    assert result["status"] == "applied"
    assert result["overwritten"] is None
    assert result["seq"] > seq
    pulled = _changes_after(client, cursor)[song_id]["data"]
    assert (pulled["title"], pulled["version"]) == ("Mine, edited", 2)
    assert _versions(session_factory, song_id) == [1, 2]


def test_a_stale_update_wins_and_returns_the_overwritten_copy(client):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Phone")
    # The web app edits the song after the phone last saw it.
    edited = client.put(f"/api/songs/{song_id}", json={"title": "Web"})
    assert edited.status_code == 200, edited.text

    [result] = _push(
        client, cursor, _mutation("update", song_id, seq, data=_song("Phone again"))
    )

    assert result["status"] == "applied"
    assert result["overwritten"]["deleted"] is False
    assert result["overwritten"]["data"]["title"] == "Web"
    assert client.get(f"/api/songs/{song_id}").json()["title"] == "Phone again"


def test_an_update_restores_a_deleted_song(client):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Gone")
    assert client.delete(f"/api/songs/{song_id}").status_code == 204

    [result] = _push(
        client, cursor, _mutation("update", song_id, seq, data=_song("Back"))
    )

    assert result["status"] == "applied"
    assert result["overwritten"] == {"deleted": True, "data": None}
    pulled = _changes_after(client, cursor)[song_id]
    assert pulled["op"] == "upsert" and pulled["data"]["title"] == "Back"
    assert client.get(f"/api/songs/{song_id}").status_code == 200


def test_a_delete_reaches_the_feed_and_can_be_repeated(client):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Short-lived")

    [deleted] = _push(client, cursor, _mutation("delete", song_id, seq))
    [again] = _push(client, cursor, _mutation("delete", song_id, deleted["seq"]))

    assert deleted["status"] == "applied" and deleted["overwritten"] is None
    # Already deleted: nothing changes, so there is no new seq.
    assert again["status"] == "applied" and again["seq"] == deleted["seq"]
    assert _changes_after(client, cursor)[song_id]["op"] == "delete"
    assert client.get(f"/api/songs/{song_id}").status_code == 404


def test_a_stale_delete_returns_the_overwritten_copy(client):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Phone")
    client.put(f"/api/songs/{song_id}", json={"title": "Web"})

    [result] = _push(client, cursor, _mutation("delete", song_id, seq))

    assert result["status"] == "applied"
    assert result["overwritten"]["data"]["title"] == "Web"
    assert _changes_after(client, cursor)[song_id]["op"] == "delete"


def test_a_delete_of_an_unknown_song_is_applied_without_a_seq(client):
    [result] = _push(client, _cursor(client), _mutation("delete", str(uuid4()), 1))

    assert result["status"] == "applied"
    assert result["seq"] is None


@pytest.mark.parametrize(
    "mutation, code",
    [
        (lambda song_id, seq: _mutation("create", song_id), "id_conflict"),
        (lambda song_id, seq: _mutation("update", str(uuid4()), seq), "not_found"),
        (lambda song_id, seq: _mutation("create", str(uuid4()), base_seq=1), "invalid"),
        (lambda song_id, seq: _mutation("update", song_id, None), "invalid"),
        (lambda song_id, seq: _mutation("delete", song_id, None), "invalid"),
        (lambda song_id, seq: _mutation("update", song_id, seq, data=None), "invalid"),
        (
            lambda song_id, seq: _mutation("delete", song_id, seq, data=_song()),
            "invalid",
        ),
    ],
)
def test_rejected_mutations_change_nothing(client, mutation, code):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Kept")
    after_create = _cursor(client)

    [result] = _push(client, cursor, mutation(song_id, seq))

    assert result["status"] == "rejected"
    assert result["error"]["code"] == code
    assert result["seq"] is None
    assert _changes_after(client, after_create) == {}
    assert client.get(f"/api/songs/{song_id}").json()["title"] == "Kept"


def test_invalid_data_is_rejected_alone_with_the_reason(client):
    cursor = _cursor(client)
    bad_id, good_id = str(uuid4()), str(uuid4())
    bad = _mutation("create", bad_id, data={"title": " ", "version": 2})
    good = _mutation("create", good_id)

    rejected, applied = _push(client, cursor, bad, good)

    assert rejected["status"] == "rejected"
    assert rejected["error"]["code"] == "invalid"
    assert "title" in rejected["error"]["detail"]
    assert "version" in rejected["error"]["detail"]
    assert applied["status"] == "applied"
    pulled = _changes_after(client, cursor)
    assert good_id in pulled and bad_id not in pulled


@pytest.mark.parametrize(
    "fields",
    [{"body": "[G]la\x00"}, {"metadata": {"links": [{"url": "x\x00"}]}}],
)
def test_a_nul_character_rejects_only_its_mutation(client, fields):
    cursor = _cursor(client)
    bad_id, good_id = str(uuid4()), str(uuid4())
    bad = _mutation("create", bad_id, data=_song(**fields))
    good = _mutation("create", good_id)

    rejected, applied = _push(client, cursor, bad, good)

    assert rejected["status"] == "rejected"
    assert rejected["error"]["code"] == "invalid"
    assert "NUL" in rejected["error"]["detail"]
    assert applied["status"] == "applied"
    pulled = _changes_after(client, cursor)
    assert good_id in pulled and bad_id not in pulled


def test_a_push_without_a_cursor_may_only_create(client):
    song_id, seq = _create(client, None, "First")

    [update] = _push(client, None, _mutation("update", song_id, seq))

    assert update["status"] == "rejected"
    assert update["error"]["code"] == "invalid"
    assert "Pull before" in update["error"]["detail"]


def test_a_push_across_a_restore_applies_nothing_until_the_client_resets(client):
    old_cursor = _cursor(client)
    song_id, seq = _create(client, old_cursor, "Before")
    asyncio.run(rotate_epoch(DATABASE_URL))

    stale = client.post(
        "/api/sync/push",
        json={
            "cursor": old_cursor,
            "mutations": [_mutation("update", song_id, seq, data=_song("Lost"))],
        },
    )

    assert stale.status_code == 410
    assert stale.json()["code"] == "cursor_reset"
    assert client.get(f"/api/songs/{song_id}").json()["title"] == "Before"

    # After the reset the client pulls again and sends base_seq 0, which the
    # server reports as stale, so the client sees the server copy it replaced.
    [result] = _push(
        client, _cursor(client), _mutation("update", song_id, 0, data=_song("After"))
    )
    assert result["status"] == "applied"
    assert result["overwritten"]["data"]["title"] == "Before"


def test_deleting_a_song_in_a_songbook_hides_its_entry(client):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "In a book")
    book = client.post("/api/songbooks", json={"name": f"Book {uuid4()}"}).json()
    added = client.post(
        f"/api/songbooks/{book['id']}/songs", params={"song_id": song_id}
    )
    assert added.status_code == 201, added.text
    after_add = _cursor(client)

    [result] = _push(client, cursor, _mutation("delete", song_id, seq))

    assert result["status"] == "applied"
    pulled = _changes_after(client, after_add)
    assert pulled[song_id]["op"] == "delete"
    assert pulled[book["id"]]["data"]["entries"] == []


def test_a_replayed_create_returns_the_stored_result(client, session_factory):
    cursor = _cursor(client)
    song_id = str(uuid4())
    create = _mutation("create", song_id, data=_song("Once"))
    [first] = _push(client, cursor, create)
    after_first = _cursor(client)

    [replay] = _push(client, cursor, create)

    assert first["status"] == "applied" and first["replayed"] is False
    assert replay == {**first, "replayed": True}
    # Not applied again: no id_conflict, no new seq and no new version.
    assert _changes_after(client, after_first) == {}
    assert _versions(session_factory, song_id) == [1]


def test_a_replayed_update_is_not_applied_again(client, session_factory):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Mine")
    update = _mutation("update", song_id, seq, data=_song("Edited"))
    [first] = _push(client, cursor, update)
    # The web app edits the song after the push; a replay must not undo it.
    client.put(f"/api/songs/{song_id}", json={"title": "Web"})

    [replay] = _push(client, cursor, update)

    assert replay == {**first, "replayed": True}
    assert replay["overwritten"] is None
    assert client.get(f"/api/songs/{song_id}").json()["title"] == "Web"
    assert _versions(session_factory, song_id) == [1, 2, 3]


def test_a_replay_keeps_the_overwritten_copy_of_the_first_answer(client):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Phone")
    client.put(f"/api/songs/{song_id}", json={"title": "Web"})
    update = _mutation("update", song_id, seq, data=_song("Phone again"))
    [first] = _push(client, cursor, update)

    [replay] = _push(client, cursor, update)

    assert first["overwritten"]["data"]["title"] == "Web"
    assert replay == {**first, "replayed": True}


def test_a_replayed_rejection_stays_rejected(client):
    cursor = _cursor(client)
    song_id = str(uuid4())
    update = _mutation("update", song_id, 1, data=_song("Late"))
    [first] = _push(client, cursor, update)
    # The song now exists, but the replay must answer as the first push did.
    _push(client, cursor, _mutation("create", song_id, data=_song("Now here")))

    [replay] = _push(client, cursor, update)

    assert first["status"] == "rejected"
    assert first["error"]["code"] == "not_found"
    assert replay == {**first, "replayed": True}
    assert client.get(f"/api/songs/{song_id}").json()["title"] == "Now here"


def test_a_mutation_repeated_in_one_push_is_applied_once(client, session_factory):
    cursor = _cursor(client)
    song_id = str(uuid4())
    create = _mutation("create", song_id, data=_song("Twice"))

    first, repeat = _push(client, cursor, create, create)

    assert first["status"] == "applied" and first["replayed"] is False
    assert repeat == {**first, "replayed": True}
    assert _versions(session_factory, song_id) == [1]


def test_a_rejected_push_stores_no_result(client):
    # A push answered 410 applies nothing, so its mutations are not stored.
    old_cursor = _cursor(client)
    asyncio.run(rotate_epoch(DATABASE_URL))
    song_id = str(uuid4())
    create = _mutation("create", song_id, data=_song("After reset"))

    stale = client.post(
        "/api/sync/push", json={"cursor": old_cursor, "mutations": [create]}
    )
    [result] = _push(client, _cursor(client), create)

    assert stale.status_code == 410
    assert result["status"] == "applied" and result["replayed"] is False


def test_concurrent_pushes_of_the_same_mutation_apply_it_once(client, session_factory):
    cursor = _cursor(client)
    song_id = str(uuid4())
    create = _mutation("create", song_id, data=_song("Raced"))
    body = {"cursor": cursor, "mutations": [create]}

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda _: client.post("/api/sync/push", json=body), range(2))
        )

    assert [response.status_code for response in responses] == [200, 200]
    results = [response.json()["results"][0] for response in responses]
    assert sorted(result["replayed"] for result in results) == [False, True]
    assert all(result["status"] == "applied" for result in results)
    assert _versions(session_factory, song_id) == [1]
