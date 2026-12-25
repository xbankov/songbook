"""Database-backed checks that deleted songs and songbooks stay hidden (#71)."""

import asyncio
import os
import zipfile
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import export as export_api
from app.database import get_db
from app.main import app
from app.migrate import upgrade_database
from app.models.song import Song, SongTab, SongVersion
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange
from app.models.tag import Tag
from app.services.auth import create_access_token
from app.services.song_packs import preview_pack
from app.tests.guitar_pro_files import binary_tab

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


def _set_deleted(session_factory, model, record_id, deleted_at) -> None:
    async def go():
        async with session_factory() as db:
            (await db.get(model, record_id)).deleted_at = deleted_at
            await db.commit()

    asyncio.run(go())


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (4, 3)).save(buffer, "PNG")
    return buffer.getvalue()


def _delete(session_factory, model, record_id) -> None:
    _set_deleted(session_factory, model, record_id, datetime.now(UTC))


@pytest.fixture
def library(session_factory):
    """Four songs by one artist in one songbook, in the order of `songs`."""
    unique = uuid4().hex
    songs = [
        Song(
            id=uuid4(),
            title=f"Song {index} {unique}",
            artist=f"Artist {unique}",
            body="[G]la",
            metadata_={},
        )
        for index in range(4)
    ]
    book = Songbook(id=uuid4(), name=f"Book {unique}")
    tag = Tag(name=f"tag-{unique}")
    for song in songs:
        song.tags = [tag]
    entries = [
        SongbookEntry(
            id=uuid4(), songbook_id=book.id, song_id=song.id, sort_order=index
        )
        for index, song in enumerate(songs)
    ]
    tab = SongTab(
        id=uuid4(),
        song_id=songs[0].id,
        filename="a.gp5",
        format="gp5",
        size=3,
        checksum="a",
        content=b"one",
    )
    version = SongVersion(
        song_id=songs[0].id, version=1, title="Song", artist="Artist", body="[G]la"
    )

    async def seed():
        async with session_factory() as db:
            db.add_all([*songs, book])
            await db.flush()
            db.add_all([*entries, tab, version])
            await db.commit()

    asyncio.run(seed())
    return SimpleNamespace(
        artist=songs[0].artist,
        songs=[song.id for song in songs],
        titles=[song.title for song in songs],
        book=book.id,
        entries=[str(entry.id) for entry in entries],
        tag=tag.name,
        tab=tab.id,
    )


def _entry_ids(client, book_id) -> list[str]:
    response = client.get(f"/api/songbooks/{book_id}")
    assert response.status_code == 200
    return [entry["id"] for entry in response.json()["entries"]]


def test_deleted_song_is_left_out_of_lists_counts_and_exports(
    client, session_factory, library
):
    _delete(session_factory, Song, library.songs[0])

    listed = client.get("/api/songs", params={"artist": library.artist})
    assert listed.headers["X-Total-Count"] == "3"
    assert str(library.songs[0]) not in {song["id"] for song in listed.json()}

    artists = client.get("/api/artists", params={"search": library.artist}).json()
    assert artists == [{"artist": library.artist, "song_count": 3}]
    by_artist = client.get(f"/api/artists/{library.artist}/songs").json()
    assert len(by_artist) == 3

    tags = {tag["name"]: tag["count"] for tag in client.get("/api/tags").json()}
    assert tags[library.tag] == 3

    exports = [
        client.get("/api/songs/export/bulk"),
        client.get(f"/api/export/songbook/{library.book}/chordpro"),
    ]
    for export in exports:
        assert export.status_code == 200
        assert library.titles[0] not in export.text
        assert library.titles[1] in export.text


def test_songbook_pdf_leaves_out_a_deleted_song(
    client, session_factory, library, monkeypatch
):
    printed = []

    def fake_pdf(songs, settings, cover, **kwargs):
        # Settings are matched to songs by position, so the counts must agree.
        assert len(kwargs["per_song"]) == len(songs)
        printed.extend(song.title for song in songs)
        return BytesIO(b"%PDF-1.4")

    monkeypatch.setattr(export_api, "generate_songbook_pdf", fake_pdf)
    _delete(session_factory, Song, library.songs[1])

    response = client.get(f"/api/export/songbook/{library.book}/pdf")

    assert response.status_code == 200
    assert printed == [library.titles[0], *library.titles[2:]]


def test_tag_used_only_by_deleted_songs_counts_zero(client, session_factory, library):
    for song_id in library.songs:
        _delete(session_factory, Song, song_id)

    tags = {tag["name"]: tag["count"] for tag in client.get("/api/tags").json()}

    assert tags[library.tag] == 0


def test_deleted_song_answers_404_by_id(client, session_factory, library):
    song = f"/api/songs/{library.songs[0]}"
    ids = {"ids": [str(library.songs[0])]}
    add = {"song_id": str(library.songs[0])}
    requests = [
        ("GET", song, {}),
        ("PUT", song, {"json": {"title": "New"}}),
        ("DELETE", song, {}),
        ("GET", f"{song}/export", {}),
        ("GET", f"{song}/sources", {}),
        ("GET", f"{song}/versions/1", {}),
        ("POST", f"{song}/versions/1/restore", {}),
        ("GET", f"{song}/tabs", {}),
        ("GET", f"{song}/tabs/{library.tab}/file", {}),
        ("GET", f"{song}/tabs/{library.tab}/score", {}),
        ("GET", f"/api/export/song/{library.songs[0]}/pdf", {}),
        ("POST", "/api/export/selected/pdf", {"json": ids}),
        ("POST", "/api/songs/export/selected", {"json": ids}),
        ("POST", f"/api/songbooks/{library.book}/songs", {"params": add}),
    ]
    assert client.get(f"{song}/tabs/{library.tab}/file").status_code == 200
    assert len(client.get(f"{song}/versions").json()) == 1

    _delete(session_factory, Song, library.songs[0])

    for method, url, options in requests:
        response = client.request(method, url, **options)
        assert response.status_code == 404, (method, url)
    assert client.get(f"{song}/versions").json() == []


def test_deleted_songbook_is_hidden_and_answers_404(client, session_factory, library):
    book = f"/api/songbooks/{library.book}"
    entry = f"{book}/songs/{library.entries[0]}"
    requests = [
        ("GET", book, {}),
        ("PUT", book, {"json": {"name": "New"}}),
        ("DELETE", book, {}),
        ("PUT", f"{book}/order", {"json": {"entry_ids": library.entries}}),
        ("POST", f"{book}/songs", {"params": {"song_id": str(library.songs[0])}}),
        ("PUT", entry, {"json": {"transpose": 1}}),
        ("DELETE", entry, {}),
        ("GET", f"/api/export/songbook/{library.book}/pdf", {}),
        ("GET", f"/api/export/songbook/{library.book}/chordpro", {}),
        ("GET", f"{book}/cover-image", {}),
        ("POST", f"{book}/cover-image", {"files": {"file": ("c.png", _png())}}),
        ("DELETE", f"{book}/cover-image", {}),
    ]
    _delete(session_factory, Songbook, library.book)

    for method, url, options in requests:
        response = client.request(method, url, **options)
        assert response.status_code == 404, (method, url)
    listed = {item["id"] for item in client.get("/api/songbooks").json()}
    assert str(library.book) not in listed


def test_entry_of_a_deleted_song_is_hidden_until_it_is_restored(
    client, session_factory, library
):
    hidden = library.entries[1]
    _delete(session_factory, Song, library.songs[1])

    assert _entry_ids(client, library.book) == [
        entry for entry in library.entries if entry != hidden
    ]
    url = f"/api/songbooks/{library.book}/songs/{hidden}"
    assert client.put(url, json={"transpose": 1}).status_code == 404
    assert client.delete(url).status_code == 404

    _set_deleted(session_factory, Song, library.songs[1], None)

    assert _entry_ids(client, library.book) == library.entries


def test_reorder_keeps_hidden_entries_behind_their_neighbour(
    client, session_factory, library
):
    first, second, third, fourth = library.entries
    # The first entry has no neighbour before it; the third follows the second.
    _delete(session_factory, Song, library.songs[0])
    _delete(session_factory, Song, library.songs[2])

    url = f"/api/songbooks/{library.book}/order"
    response = client.put(url, json={"entry_ids": [fourth, second]})

    assert response.status_code == 200
    assert [entry["id"] for entry in response.json()["entries"]] == [fourth, second]
    # A client cannot know about hidden entries, so naming one is an error.
    with_hidden = client.put(url, json={"entry_ids": [fourth, second, third]})
    assert with_hidden.status_code == 400

    _set_deleted(session_factory, Song, library.songs[0], None)
    _set_deleted(session_factory, Song, library.songs[2], None)
    assert _entry_ids(client, library.book) == [first, fourth, second, third]


def test_import_does_not_match_a_deleted_song(client, session_factory, library):
    def preview() -> dict:
        body = f"{{title: {library.titles[0]}}}\n{{artist: {library.artist}}}\n[G]la"
        response = client.post(
            "/api/songs/import/files",
            files={"files": ("song.cho", body.encode(), "text/plain")},
        )
        assert response.status_code == 200
        return response.json()["entries"][0]

    assert preview()["duplicate"]

    _delete(session_factory, Song, library.songs[0])

    assert not preview()["duplicate"]


def test_guitar_pro_import_does_not_attach_to_a_deleted_song(
    client, session_factory, library
):
    song_id = str(library.songs[0])
    tab = binary_tab(library.titles[0], library.artist)

    def post(query: str = "") -> dict:
        response = client.post(
            f"/api/songs/import/guitar-pro{query}", files={"files": ("song.gp5", tab)}
        )
        assert response.is_success
        return response.json()

    assert post()["entries"][0]["status"] == "matched"

    _delete(session_factory, Song, library.songs[0])

    assert post()["entries"][0]["status"] == "new"
    [imported] = post("?dry_run=false")["imported"]
    assert imported["new_song"]
    assert imported["song_id"] != song_id
    assert client.get(f"/api/songs/{imported['song_id']}").status_code == 200
    tabs = select(SongTab.filename).where(SongTab.song_id == library.songs[0])
    assert _rows(session_factory, tabs) == ["a.gp5"]


def test_pack_preview_does_not_match_a_deleted_song(session_factory, library, tmp_path):
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as zip_file:
        zip_file.writestr(
            "song.cho",
            f"{{title: {library.titles[0]}}}\n{{artist: {library.artist}}}\n[G]la",
        )

    def duplicate() -> bool:
        async def go():
            async with session_factory() as db:
                [entry] = await preview_pack(db, archive)
                return entry.duplicate

        return asyncio.run(go())

    assert duplicate()

    _delete(session_factory, Song, library.songs[0])

    assert not duplicate()


def _rows(session_factory, statement) -> list:
    async def go():
        async with session_factory() as db:
            return (await db.execute(statement)).scalars().all()

    return asyncio.run(go())


def test_rest_song_delete_keeps_everything_stored(client, session_factory, library):
    song_id = library.songs[0]

    assert client.delete(f"/api/songs/{song_id}").status_code == 204

    assert client.get(f"/api/songs/{song_id}").status_code == 404
    assert client.delete(f"/api/songs/{song_id}").status_code == 404
    deleted_at = _rows(
        session_factory, select(Song.deleted_at).where(Song.id == song_id)
    )
    assert deleted_at[0] is not None
    for model in (SongVersion, SongTab, SongbookEntry):
        count = select(func.count()).select_from(model).where(model.song_id == song_id)
        assert _rows(session_factory, count) == [1], model
    flags = select(SyncChange.deleted).where(SyncChange.entity_id == song_id)
    assert _rows(session_factory, flags) == [True]


def test_rest_songbook_delete_keeps_its_entries_and_songs(
    client, session_factory, library
):
    url = f"/api/songbooks/{library.book}"

    assert client.delete(url).status_code == 204

    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get(f"/api/songs/{library.songs[0]}").status_code == 200
    flags = select(SyncChange.deleted).where(SyncChange.entity_id == library.book)
    assert _rows(session_factory, flags) == [True]

    _set_deleted(session_factory, Songbook, library.book, None)
    assert _entry_ids(client, library.book) == library.entries
