"""Database-backed checks of POST /api/sync/push for songs (#71)."""

import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from app.database import get_db
from app.main import app
from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.models.song import Song, SongVersion
from app.services.auth import create_access_token
from app.services.catalog import import_catalog
from app.sync_epoch import rotate_epoch
from app.tests.test_catalog import EMPTY_ROW, _write
from app.tests.test_spotify_links import SPOTIFY, TRACK
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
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
    assert result["overwritten"] is None
    assert result["error"] is None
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
    assert pulled["op"] == "upsert"
    assert pulled["data"]["title"] == "Back"
    assert client.get(f"/api/songs/{song_id}").status_code == 200


def test_a_delete_reaches_the_feed_and_can_be_repeated(client):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Short-lived")

    [deleted] = _push(client, cursor, _mutation("delete", song_id, seq))
    [again] = _push(client, cursor, _mutation("delete", song_id, deleted["seq"]))

    assert deleted["status"] == "applied"
    assert deleted["overwritten"] is None
    # Already deleted: nothing changes, so there is no new seq.
    assert again["status"] == "applied"
    assert again["seq"] == deleted["seq"]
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
    ("mutation", "code"),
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
    assert good_id in pulled
    assert bad_id not in pulled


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
    assert good_id in pulled
    assert bad_id not in pulled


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

    assert first["status"] == "applied"
    assert first["replayed"] is False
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

    assert first["status"] == "applied"
    assert first["replayed"] is False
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
    assert result["status"] == "applied"
    assert result["replayed"] is False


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


def _book(name: str = "Book", entries: list[dict] | None = None, **fields) -> dict:
    return {"name": name, "entries": entries or [], **fields}


def _entry(song_id: str, entry_id: str | None = None, **fields) -> dict:
    return {"id": entry_id or str(uuid4()), "song_id": song_id, **fields}


def _book_mutation(
    op: str, songbook_id: str, base_seq: int | None = None, **fields
) -> dict:
    return {
        "mutation_id": str(uuid4()),
        "type": "songbook",
        "op": op,
        "id": songbook_id,
        "base_seq": base_seq,
        "data": None if op == "delete" else _book(),
        **fields,
    }


def _create_book(
    client: TestClient, cursor: str | None, entries: list[dict]
) -> tuple[str, int]:
    songbook_id = str(uuid4())
    [result] = _push(
        client,
        cursor,
        _book_mutation("create", songbook_id, data=_book(entries=entries)),
    )
    assert result["status"] == "applied", result
    return songbook_id, result["seq"]


def _pulled_entries(client: TestClient, cursor: str, songbook_id: str) -> list:
    data = _changes_after(client, cursor)[songbook_id]["data"]
    return [(entry["id"], entry["song_id"]) for entry in data["entries"]]


def test_a_songbook_created_with_new_songs_reaches_the_feed(client):
    cursor = _cursor(client)
    song_id, songbook_id = str(uuid4()), str(uuid4())
    entry = _entry(song_id, transpose=-2, double_column=1, capo=3)
    data = _book(
        f"Camp {uuid4()}",
        [entry],
        subtitle="Summer",
        chord_diagrams="all",
        print_settings={"paper_size": "A5"},
    )

    created_song, created_book = _push(
        client,
        None,
        _mutation("create", song_id, data=_song("New")),
        _book_mutation("create", songbook_id, data=data),
    )

    assert created_song["status"] == "applied"
    assert created_book["status"] == "applied"
    assert created_book["seq"] is not None
    pulled = _changes_after(client, cursor)[songbook_id]
    assert pulled["seq"] == created_book["seq"]
    assert pulled["data"]["name"] == data["name"]
    assert pulled["data"]["subtitle"] == "Summer"
    assert pulled["data"]["chord_diagrams"] == "all"
    assert pulled["data"]["print_settings"]["paper_size"] == "A5"
    assert pulled["data"]["entries"] == [entry]
    rest = client.get(f"/api/songbooks/{songbook_id}").json()
    assert [e["song"]["title"] for e in rest["entries"]] == ["New"]


def test_a_songbook_update_replaces_its_entries(client):
    cursor = _cursor(client)
    first, _ = _create(client, cursor, "First")
    second, _ = _create(client, cursor, "Second")
    kept, dropped = _entry(first), _entry(second)
    songbook_id, seq = _create_book(client, cursor, [kept, dropped])
    added = _entry(second)
    edited = {**kept, "transpose": 5}

    [result] = _push(
        client,
        cursor,
        _book_mutation(
            "update", songbook_id, seq, data=_book("Renamed", [added, edited])
        ),
    )

    assert result["status"] == "applied"
    assert result["overwritten"] is None
    assert result["seq"] > seq
    pulled = _changes_after(client, cursor)[songbook_id]["data"]
    assert pulled["name"] == "Renamed"
    assert [e["id"] for e in pulled["entries"]] == [added["id"], kept["id"]]
    assert pulled["entries"][1]["transpose"] == 5


def test_a_stale_songbook_update_returns_the_overwritten_copy(client):
    cursor = _cursor(client)
    song_id, _ = _create(client, cursor, "In it")
    entry = _entry(song_id)
    songbook_id, seq = _create_book(client, cursor, [entry])
    edited = client.put(f"/api/songbooks/{songbook_id}", json={"name": "Web"})
    assert edited.status_code == 200, edited.text
    update = _book_mutation("update", songbook_id, seq, data=_book("Phone", [entry]))

    [result] = _push(client, cursor, update)
    [replay] = _push(client, cursor, update)

    assert result["status"] == "applied"
    assert result["overwritten"]["deleted"] is False
    assert result["overwritten"]["data"]["name"] == "Web"
    assert result["overwritten"]["data"]["entries"] == [
        {**entry, "transpose": 0, "double_column": 0, "capo": None}
    ]
    assert replay == {**result, "replayed": True}
    assert client.get(f"/api/songbooks/{songbook_id}").json()["name"] == "Phone"


def test_a_songbook_update_restores_a_deleted_songbook(client):
    cursor = _cursor(client)
    songbook_id, seq = _create_book(client, cursor, [])
    assert client.delete(f"/api/songbooks/{songbook_id}").status_code == 204

    [result] = _push(
        client,
        cursor,
        _book_mutation("update", songbook_id, seq, data=_book("Back")),
    )

    assert result["status"] == "applied"
    assert result["overwritten"] == {"deleted": True, "data": None}
    assert client.get(f"/api/songbooks/{songbook_id}").json()["name"] == "Back"


def test_a_songbook_delete_reaches_the_feed(client):
    cursor = _cursor(client)
    songbook_id, seq = _create_book(client, cursor, [])

    [deleted] = _push(client, cursor, _book_mutation("delete", songbook_id, seq))
    [again] = _push(
        client, cursor, _book_mutation("delete", songbook_id, deleted["seq"])
    )

    assert deleted["status"] == "applied"
    assert deleted["overwritten"] is None
    assert again["status"] == "applied"
    assert again["seq"] == deleted["seq"]
    assert _changes_after(client, cursor)[songbook_id]["op"] == "delete"
    assert client.get(f"/api/songbooks/{songbook_id}").status_code == 404


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        (
            lambda book_id, seq, song_id: _book_mutation(
                "update", book_id, seq, data=_book(entries=[_entry(str(uuid4()))])
            ),
            "unknown_song",
        ),
        (
            lambda book_id, seq, song_id: _book_mutation("create", book_id),
            "id_conflict",
        ),
        (
            lambda book_id, seq, song_id: _book_mutation("update", str(uuid4()), seq),
            "not_found",
        ),
        (
            lambda book_id, seq, song_id: _book_mutation(
                "update", book_id, seq, data={"name": "No entries", "id": book_id}
            ),
            "invalid",
        ),
        (
            lambda book_id, seq, song_id: _book_mutation(
                "update", book_id, None, data=_book("No base_seq")
            ),
            "invalid",
        ),
    ],
)
def test_rejected_songbook_mutations_change_nothing(client, mutation, code):
    cursor = _cursor(client)
    song_id, _ = _create(client, cursor, "Kept")
    songbook_id, seq = _create_book(client, cursor, [_entry(song_id)])
    after_create = _cursor(client)

    [result] = _push(client, cursor, mutation(songbook_id, seq, song_id))

    assert result["status"] == "rejected"
    assert result["error"]["code"] == code
    assert _changes_after(client, after_create) == {}
    stored = client.get(f"/api/songbooks/{songbook_id}").json()
    assert stored["name"] == "Book"
    assert [e["song_id"] for e in stored["entries"]] == [song_id]


def test_an_entry_id_of_another_songbook_is_an_id_conflict(client):
    cursor = _cursor(client)
    song_id, _ = _create(client, cursor, "Shared")
    entry = _entry(song_id)
    _create_book(client, cursor, [entry])
    songbook_id = str(uuid4())

    [result] = _push(
        client,
        cursor,
        _book_mutation("create", songbook_id, data=_book(entries=[entry])),
    )

    assert result["status"] == "rejected"
    assert result["error"]["code"] == "id_conflict"
    assert entry["id"] in result["error"]["detail"]
    assert client.get(f"/api/songbooks/{songbook_id}").status_code == 404


def test_an_entry_may_name_a_deleted_song_and_stays_hidden(client):
    cursor = _cursor(client)
    song_id, song_seq = _create(client, cursor, "Gone")
    _push(client, cursor, _mutation("delete", song_id, song_seq))
    entry = _entry(song_id)

    songbook_id, _ = _create_book(client, cursor, [entry])

    assert _pulled_entries(client, cursor, songbook_id) == []
    # Restoring the song brings the entry back.
    _push(client, cursor, _mutation("update", song_id, 0, data=_song("Back")))
    assert _pulled_entries(client, cursor, songbook_id) == [(entry["id"], song_id)]


def test_a_songbook_update_keeps_hidden_entries_in_place(client):
    cursor = _cursor(client)
    ids = [_create(client, cursor, title)[0] for title in ("A", "B", "C")]
    a, b, c = (_entry(song_id) for song_id in ids)
    songbook_id, _ = _create_book(client, cursor, [a, b, c])
    assert client.delete(f"/api/songs/{ids[1]}").status_code == 204
    after_delete = _cursor(client)
    seq = _changes_after(client, cursor)[songbook_id]["seq"]

    # The client only sees A and C; it reorders them.
    [result] = _push(
        client,
        after_delete,
        _book_mutation("update", songbook_id, seq, data=_book(entries=[c, a])),
    )

    assert result["status"] == "applied"
    assert result["overwritten"] is None
    assert _pulled_entries(client, cursor, songbook_id) == [
        (c["id"], ids[2]),
        (a["id"], ids[0]),
    ]
    # B was stored after A, so it comes back after A.
    _push(client, after_delete, _mutation("update", ids[1], 0, data=_song("B")))
    assert [e for e, _ in _pulled_entries(client, cursor, songbook_id)] == [
        c["id"],
        a["id"],
        b["id"],
    ]


def test_a_song_and_songbook_pushed_together_stay_consistent(client):
    # The song is deleted and the songbook edited in one push; the songbook's
    # later copy must still hide the entry of the deleted song.
    cursor = _cursor(client)
    song_id, song_seq = _create(client, cursor, "Leaving")
    entry = _entry(song_id)
    songbook_id, _seq = _create_book(client, cursor, [entry])

    deleted, updated = _push(
        client,
        cursor,
        _mutation("delete", song_id, song_seq),
        _book_mutation("update", songbook_id, 0, data=_book("Edited", [entry])),
    )

    assert deleted["status"] == "applied"
    assert updated["status"] == "applied"
    # base_seq 0 is stale: the overwritten copy no longer shows the entry.
    assert updated["overwritten"]["data"]["entries"] == []
    pulled = _changes_after(client, cursor)[songbook_id]["data"]
    assert (pulled["name"], pulled["entries"]) == ("Edited", [])


def test_a_new_entry_does_not_deadlock_with_an_edit_of_its_song(
    client, session_factory
):
    cursor = _cursor(client)
    song_id, _ = _create(client, cursor, "Before")
    book_id, seq = _create_book(client, cursor, [])
    # The new song is written first, so the push holds the feed lock when it
    # adds the entry.
    mutations = [
        _mutation("create", str(uuid4())),
        _book_mutation("update", book_id, seq, data=_book(entries=[_entry(song_id)])),
    ]

    async def edit_song_during_the_push(pool: ThreadPoolExecutor):
        async with session_factory() as edit, session_factory() as watch:
            # What a REST edit does: lock the song, then wait for the feed
            # lock when the change is flushed.
            song = (
                await edit.execute(
                    select(Song).where(Song.id == UUID(song_id)).with_for_update()
                )
            ).scalar_one()
            pid = (await edit.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            push = pool.submit(_push, client, cursor, *mutations)
            # pg_locks is read live. pg_stat_activity is cached until the
            # transaction ends, so it would hide a push that connects after
            # the first look.
            blocked = text(
                "SELECT count(*) FROM pg_locks "
                "WHERE NOT granted AND :pid = ANY(pg_blocking_pids(pid))"
            )
            deadline = time.monotonic() + 10
            while (await watch.execute(blocked, {"pid": pid})).scalar_one() == 0:
                assert time.monotonic() < deadline, "the push never met the song lock"
                await asyncio.sleep(0.02)
            song.title = "Edited"
            await edit.commit()
        return push

    with ThreadPoolExecutor(max_workers=1) as pool:
        results = asyncio.run(edit_song_during_the_push(pool)).result(timeout=10)

    assert [result["status"] for result in results] == ["applied", "applied"]
    assert client.get(f"/api/songs/{song_id}").json()["title"] == "Edited"
    [entry] = client.get(f"/api/songbooks/{book_id}").json()["entries"]
    assert entry["song_id"] == song_id


@pytest.fixture
def catalog(session_factory, tmp_path):
    """A catalog that knows one Spotify track of "Dancing Queen" by ABBA."""
    queen = EMPTY_ROW | {"title": "Dancing Queen", "artist": "ABBA"}
    rows = [queen | {"wikidata_id": "Q1", "spotify_track_id": TRACK}]

    async def fill():
        async with session_factory() as db, db.begin():
            await import_catalog(db, _write(tmp_path, rows))

    async def empty():
        async with session_factory() as db, db.begin():
            await db.execute(delete(CatalogSong))

    asyncio.run(fill())
    try:
        yield
    finally:
        asyncio.run(empty())


def _queen() -> dict:
    return _song("Dancing Queen", artist="ABBA")


@pytest.mark.spotify_lookup
def test_a_pushed_create_gets_its_spotify_link_on_the_next_pull(client, catalog):
    cursor = _cursor(client)
    song_id = str(uuid4())

    [result] = _push(client, cursor, _mutation("create", song_id, data=_queen()))

    assert result["status"] == "applied"
    pulled = _changes_after(client, cursor)[song_id]
    # The result is the song as the client sent it; the link is a later change.
    assert pulled["seq"] > result["seq"]
    [link] = pulled["data"]["metadata"]["listening_links"]
    assert link["url"] == SPOTIFY
    assert link["found"]["confidence"] == "high"
    assert pulled["data"]["version"] == 1


@pytest.mark.spotify_lookup
def test_a_pushed_update_or_a_deleted_create_is_not_looked_up(
    client, session_factory, catalog
):
    cursor = _cursor(client)
    song_id, seq = _create(client, cursor, "Waterloo")
    deleted_id = str(uuid4())

    _push(
        client,
        cursor,
        _mutation("update", song_id, seq, data=_queen()),
        _mutation("create", deleted_id, data=_queen()),
        _mutation("delete", deleted_id, 0),
    )

    async def stored(song_id: str) -> dict:
        async with session_factory() as db:
            return (await db.get(Song, UUID(song_id))).metadata_

    assert "listening_links" not in asyncio.run(stored(song_id))
    assert "listening_links" not in asyncio.run(stored(deleted_id))
