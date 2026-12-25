"""Two offline clients syncing one library through the sync API (#71).

Each client follows the client duties in docs/sync-protocol.md: it keeps a
local copy, a cursor and an outbox, pushes and then pulls, and starts over
after a cursor reset.
"""

import asyncio
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.database import get_db
from app.main import app
from app.migrate import upgrade_database
from app.services.auth import create_access_token
from app.sync_epoch import rotate_epoch

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)

# Fields the server owns; a client leaves them out of what it pushes.
SERVER_OWNED = {"id", "version", "created_at", "updated_at", "has_cover_image"}

Key = tuple[str, str]


@pytest.fixture
def http():
    upgrade_database(DATABASE_URL)
    # NullPool: the tests and the client run in different event loops.
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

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
        asyncio.run(engine.dispose())


class OfflineClient:
    """A minimal sync client, as the protocol asks a real one to behave."""

    def __init__(self, http: TestClient) -> None:
        self.http = http
        self.cursor: str | None = None
        self.records: dict[Key, dict] = {}
        self.seqs: dict[Key, int] = {}
        # One unsent mutation per record, in the order the user made them.
        self.outbox: dict[Key, dict] = {}
        self.warnings: list[dict] = []
        self.errors: list[dict] = []

    # Local changes, made while offline.

    def create(self, kind: str, data: dict) -> str:
        record_id = str(uuid4())
        key = (kind, record_id)
        self.records[key] = data
        self.outbox[key] = self._mutation(kind, "create", record_id, None, data)
        return record_id

    def update(self, kind: str, record_id: str, **changes) -> None:
        key = (kind, record_id)
        data = {**_pushable(self.records[key]), **changes}
        self.records[key] = data
        queued = self.outbox.get(key)
        if queued is not None and queued["op"] == "create":
            queued["data"] = data
        else:
            self.outbox[key] = self._mutation(
                kind, "update", record_id, self.seqs[key], data
            )

    def delete(self, kind: str, record_id: str) -> None:
        key = (kind, record_id)
        del self.records[key]
        queued = self.outbox.get(key)
        if queued is not None and queued["op"] == "create":
            # The server never saw the record.
            del self.outbox[key]
        else:
            self.outbox[key] = self._mutation(
                kind, "delete", record_id, self.seqs[key], None
            )

    # Talking to the server.

    def sync(self) -> None:
        if self.outbox:
            self.push()
        self.pull()

    def push(self) -> list[dict]:
        response = self.send_outbox()
        if response.status_code == 410:
            self._reset()
            self.pull()
            response = self.send_outbox()
        assert response.status_code == 200, response.text
        results = response.json()["results"]
        self.handle_results(results)
        return results

    def send_outbox(self):
        return self.http.post(
            "/api/sync/push",
            json={"cursor": self.cursor, "mutations": list(self.outbox.values())},
        )

    def handle_results(self, results: list[dict]) -> None:
        by_mutation = {m["mutation_id"]: key for key, m in self.outbox.items()}
        for result in results:
            key = by_mutation[result["mutation_id"]]
            del self.outbox[key]
            if result["status"] == "rejected":
                self.errors.append(result)
                continue
            if result["seq"] is not None:
                self.seqs[key] = result["seq"]
            if result["overwritten"] is not None:
                self.warnings.append(result)

    def pull(self) -> None:
        while True:
            params: dict = {"limit": 1000}
            if self.cursor is not None:
                params["since"] = self.cursor
            response = self.http.get("/api/sync/changes", params=params)
            if response.status_code == 410:
                self._reset()
                continue
            assert response.status_code == 200, response.text
            page = response.json()
            for change in page["changes"]:
                key = (change["type"], change["id"])
                self.seqs[key] = change["seq"]
                if change["op"] == "upsert":
                    self.records[key] = change["data"]
                else:
                    self.records.pop(key, None)
            self.cursor = page["cursor"]
            if not page["has_more"]:
                return

    def _reset(self) -> None:
        """Start over after a cursor reset, as the protocol describes."""
        self.cursor = None
        for mutation in self.outbox.values():
            if mutation["op"] != "create":
                mutation["base_seq"] = 0

    @staticmethod
    def _mutation(
        kind: str, op: str, record_id: str, base_seq: int | None, data: dict | None
    ) -> dict:
        return {
            "mutation_id": str(uuid4()),
            "type": kind,
            "op": op,
            "id": record_id,
            "base_seq": base_seq,
            "data": data,
        }

    def titled(self, title: str) -> list[dict]:
        return [
            data
            for (kind, _), data in self.records.items()
            if kind == "song" and data["title"] == title
        ]


def _pushable(record: dict) -> dict:
    return {name: value for name, value in record.items() if name not in SERVER_OWNED}


def _song(title: str) -> dict:
    return {"title": title, "artist": "Artist", "body": "[G]la", "tags": ["camp"]}


def _entry(song_id: str) -> dict:
    return {"id": str(uuid4()), "song_id": song_id, "transpose": 0, "double_column": 0}


def _rest_song(http: TestClient, title: str) -> str:
    response = http.post("/api/songs", json=_song(title))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _synced_pair(http: TestClient) -> tuple[OfflineClient, OfflineClient]:
    first, second = OfflineClient(http), OfflineClient(http)
    first.pull()
    second.pull()
    return first, second


def _assert_same_library(http: TestClient, *clients: OfflineClient) -> None:
    server = OfflineClient(http)
    server.pull()
    for client in clients:
        assert client.outbox == {}
        assert client.errors == []
        assert client.records == server.records


def test_two_clients_converge_after_offline_changes(http):
    tag = uuid4()
    shared = _rest_song(http, f"Shared {tag}")
    doomed = _rest_song(http, f"Doomed {tag}")
    first, second = _synced_pair(http)

    # Both clients work offline on different records.
    new_song = first.create("song", _song(f"From first {tag}"))
    book = first.create(
        "songbook",
        {
            "name": f"Camp {tag}",
            "entries": [_entry(new_song), _entry(doomed), _entry(shared)],
        },
    )
    first.update("song", shared, title=f"Shared, edited {tag}")
    first.delete("song", doomed)
    second.create("song", _song(f"From second {tag}"))
    dropped = second.create("song", _song(f"Never sent {tag}"))
    second.delete("song", dropped)

    first.sync()
    second.sync()
    first.sync()

    _assert_same_library(http, first, second)
    assert first.warnings == second.warnings == []
    for title in (
        f"From first {tag}",
        f"From second {tag}",
        f"Shared, edited {tag}",
    ):
        assert len(second.titled(title)) == 1, title
    assert second.titled(f"Doomed {tag}") == []
    assert second.titled(f"Never sent {tag}") == []
    songbook = second.records[("songbook", book)]
    # The entry for the deleted song stays hidden from both clients.
    assert [e["song_id"] for e in songbook["entries"]] == [new_song, shared]


def test_deletes_on_one_client_reach_the_other(http):
    tag = uuid4()
    song = _rest_song(http, f"Song {tag}")
    first, second = _synced_pair(http)
    book = first.create("songbook", {"name": f"Book {tag}", "entries": [_entry(song)]})
    first.sync()
    second.sync()
    assert ("songbook", book) in second.records

    first.delete("songbook", book)
    first.delete("song", song)
    first.sync()
    second.sync()

    _assert_same_library(http, first, second)
    assert ("songbook", book) not in second.records
    assert ("song", song) not in second.records


def _race(http: TestClient) -> tuple[str, list[str], list[str]]:
    """Both clients edit one song offline; the first one pushes first."""
    song = _rest_song(http, "Before")
    first, second = _synced_pair(http)
    first.update("song", song, title="First")
    second.update("song", song, title="Second")

    first.sync()
    second.sync()
    first.sync()

    _assert_same_library(http, first, second)
    return (
        first.records[("song", song)]["title"],
        [w["overwritten"]["data"]["title"] for w in first.warnings],
        [w["overwritten"]["data"]["title"] for w in second.warnings],
    )


def test_a_conflict_ends_the_same_way_every_time(http):
    outcomes = [_race(http) for _ in range(3)]

    # The last push wins, and its client is warned about the copy it replaced.
    assert outcomes == [("Second", [], ["First"])] * 3


def test_a_retried_push_after_a_lost_response_creates_no_duplicates(http):
    tag = uuid4()
    first, second = _synced_pair(http)
    first.create("song", _song(f"Once {tag}"))
    book = first.create("songbook", {"name": f"Once {tag}", "entries": []})

    # The server applies the push, but the client never sees the answer.
    assert first.send_outbox().status_code == 200
    results = first.push()

    assert [r["replayed"] for r in results] == [True, True]
    assert all(r["status"] == "applied" for r in results)
    first.pull()
    second.sync()
    _assert_same_library(http, first, second)
    assert len(second.titled(f"Once {tag}")) == 1
    assert ("songbook", book) in second.records


def test_clients_start_over_after_a_restore(http):
    tag = uuid4()
    song = _rest_song(http, f"Before {tag}")
    first, second = _synced_pair(http)
    second.update("song", song, title=f"Offline {tag}")

    # Every restore path writes a new epoch through this function.
    asyncio.run(rotate_epoch(DATABASE_URL))
    second.sync()
    first.sync()

    _assert_same_library(http, first, second)
    assert first.records[("song", song)]["title"] == f"Offline {tag}"
    # After a reset the server cannot tell an old edit from a new one, so the
    # client is warned about the server copy it replaced.
    [warning] = second.warnings
    assert warning["overwritten"]["data"]["title"] == f"Before {tag}"
