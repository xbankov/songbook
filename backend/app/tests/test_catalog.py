"""Song metadata catalog: download, file checks and import (#345).

Every catalog here is a small synthetic file; nothing is downloaded from the
internet.
"""

import asyncio
import contextlib
import csv
import gzip
import hashlib
import io
import os
import uuid
from pathlib import Path

import pytest
import requests
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import catalog as cli
from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.services import catalog
from app.services.catalog import (
    COLUMNS,
    CatalogDataset,
    CatalogError,
    download_dataset,
    import_catalog,
    pinned_dataset,
    read_rows,
)
from app.tests.test_song_packs import PackServer

MBID = "5b11f4ce-a62d-471e-81fc-a69a8278c7da"
ROW = {
    "wikidata_id": "Q1",
    "title": " Amazing Grace ",
    "artist": "Judy Collins; Joan Baez",
    "release_year": "1970",
    "genres": "folk|gospel|folk| ",
    "spotify_track_id": "4uLU6hMCjMI75M1A2tKUQC",
    "youtube_video_id": "CDdvReNKKuk",
    "isrc": "us-abc-70-00001",
    "musicbrainz_recording_id": MBID,
    "popularity": "12",
}
EMPTY_ROW = dict.fromkeys(COLUMNS, "") | {"wikidata_id": "Q2", "title": "X"}


def _csv_bytes(rows: list[dict[str, str]], header=COLUMNS) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(header)
    for row in rows:
        writer.writerow([row.get(column, "") for column in header])
    return gzip.compress(text.getvalue().encode("utf-8"))


def _write(tmp_path: Path, rows: list[dict[str, str]], **kwargs) -> Path:
    path = tmp_path / "catalog.csv.gz"
    path.write_bytes(_csv_bytes(rows, **kwargs))
    return path


def _dataset(url: str, body: bytes, **overrides) -> CatalogDataset:
    values = {
        "version": "2026-12-01",
        "url": url,
        "size_bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }
    values.update(overrides)
    return CatalogDataset.model_construct(**values)


def test_rows_are_checked_and_converted(tmp_path):
    rows = list(read_rows(_write(tmp_path, [ROW, EMPTY_ROW])))

    assert rows == [
        {
            "wikidata_id": "Q1",
            "title": "Amazing Grace",
            "artist": "Judy Collins; Joan Baez",
            "release_year": 1970,
            "genres": ["folk", "gospel"],
            "spotify_track_id": "4uLU6hMCjMI75M1A2tKUQC",
            "youtube_video_id": "CDdvReNKKuk",
            "isrc": "USABC7000001",
            "musicbrainz_recording_id": uuid.UUID(MBID),
            "popularity": 12,
        },
        {
            "wikidata_id": "Q2",
            "title": "X",
            "artist": None,
            "release_year": None,
            "genres": [],
            "spotify_track_id": None,
            "youtube_video_id": None,
            "isrc": None,
            "musicbrainz_recording_id": None,
            "popularity": None,
        },
    ]


def test_unicode_titles_are_kept(tmp_path):
    [row] = read_rows(_write(tmp_path, [EMPTY_ROW | {"title": "Píseň – 歌"}]))

    assert row["title"] == "Píseň – 歌"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"wikidata_id": ""}, "wikidata_id is empty"),
        ({"wikidata_id": "P31"}, "wikidata_id 'P31' is not valid"),
        ({"title": " "}, "title is empty"),
        ({"title": "x" * 501}, "title is longer than 500"),
        ({"release_year": "19x0"}, "release_year '19x0' is not a whole number"),
        ({"release_year": "-5"}, "is not a whole number"),
        ({"release_year": "2200"}, "release_year 2200 is not between 1 and 2100"),
        # "1970" in full-width digits.
        ({"release_year": "\uff11\uff19\uff17\uff10"}, "is not a whole number"),
        ({"genres": "|".join(f"g{n}" for n in range(21))}, "more than 20 genres"),
        ({"genres": "x" * 101}, "a genre is longer than 100"),
        ({"spotify_track_id": "short"}, "spotify_track_id 'short' is not valid"),
        ({"youtube_video_id": "<script>xx"}, "youtube_video_id"),
        ({"isrc": "12345"}, "isrc '12345' is not valid"),
        ({"musicbrainz_recording_id": "nope"}, "musicbrainz_recording_id 'nope'"),
        ({"popularity": "99999999999"}, "popularity 99999999999 is not between"),
        ({"title": "a\x00b"}, "NUL character"),
    ],
)
def test_a_malformed_row_refuses_the_file_and_names_the_line(tmp_path, change, message):
    path = _write(tmp_path, [EMPTY_ROW, ROW | change])

    with pytest.raises(CatalogError, match="Line 3 of the catalog file") as error:
        list(read_rows(path))

    assert message in str(error.value)


def test_a_row_with_the_wrong_number_of_fields_is_refused(tmp_path):
    body = ",".join(COLUMNS) + "\nQ1,Title\n"
    path = tmp_path / "catalog.csv.gz"
    path.write_bytes(gzip.compress(body.encode()))

    with pytest.raises(CatalogError, match="expected 10 fields, found 2"):
        list(read_rows(path))


def test_a_file_with_another_header_is_refused(tmp_path):
    path = _write(tmp_path, [ROW], header=COLUMNS[:-1])

    with pytest.raises(CatalogError, match="expected header"):
        list(read_rows(path))


def test_an_empty_file_is_refused(tmp_path):
    path = tmp_path / "catalog.csv.gz"
    path.write_bytes(gzip.compress(b""))

    with pytest.raises(CatalogError, match="expected header"):
        list(read_rows(path))


def test_a_file_that_is_not_gzip_is_refused(tmp_path):
    path = tmp_path / "catalog.csv.gz"
    path.write_bytes(b"<html>Not found</html>")

    with pytest.raises(CatalogError, match="not a complete gzip file"):
        list(read_rows(path))


def test_a_truncated_file_is_refused(tmp_path):
    body = _csv_bytes([ROW | {"wikidata_id": f"Q{n}"} for n in range(1, 200)])
    path = tmp_path / "catalog.csv.gz"
    path.write_bytes(body[: len(body) // 2])

    with pytest.raises(CatalogError, match="not a complete gzip file"):
        list(read_rows(path))


def test_a_file_that_is_not_utf8_is_refused(tmp_path):
    body = (",".join(COLUMNS) + "\nQ1,Caf\xe9,,,,,,,,\n").encode("latin-1")
    path = tmp_path / "catalog.csv.gz"
    path.write_bytes(gzip.compress(body))

    with pytest.raises(CatalogError, match="not valid UTF-8"):
        list(read_rows(path))


def test_a_file_that_unpacks_too_large_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "MAX_UNPACKED_BYTES", 1000)
    rows = [EMPTY_ROW | {"wikidata_id": f"Q{n}"} for n in range(1, 5000)]
    path = _write(tmp_path, rows)

    with pytest.raises(CatalogError, match="unpacks to more than 1000 bytes"):
        list(read_rows(path))


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "http://example.org/catalog.csv.gz"},
        {"size_bytes": 1024**3 + 1},
        {"sha256": None},
        {"version": "../etc"},
    ],
)
def test_an_unsafe_dataset_definition_is_rejected(overrides):
    values = {
        "version": "2026-12-01",
        "url": "https://example.org/catalog.csv.gz",
        "size_bytes": 1000,
        "sha256": "0" * 64,
    } | overrides

    with pytest.raises(ValidationError):
        CatalogDataset(**values)


def test_the_pinned_dataset_is_a_published_release():
    dataset = pinned_dataset()

    assert dataset.url.startswith(
        "https://github.com/xbankov/songbook/releases/download/catalog-"
    )
    assert dataset.url.endswith(f"/catalog-{dataset.version}.csv.gz")


def test_without_a_pinned_dataset_there_is_nothing_to_import(monkeypatch):
    monkeypatch.setattr(catalog, "PINNED_DATASET", None)

    with pytest.raises(CatalogError, match="no song catalog pinned yet"):
        pinned_dataset()


@pytest.fixture
def server():
    file_server = PackServer(_csv_bytes([ROW]))
    yield file_server
    file_server.close()


def test_the_dataset_downloads_once_per_version(server, tmp_path):
    dataset = _dataset(server.url, server.body)

    path = download_dataset(dataset, tmp_path)
    again = download_dataset(dataset, tmp_path)

    assert path == again == tmp_path / "catalog-2026-12-01.csv.gz"
    assert path.read_bytes() == server.body
    assert len(server.requests) == 1


def test_a_checksum_mismatch_stops_the_download(server, tmp_path):
    with pytest.raises(CatalogError, match="does not match the checksum"):
        download_dataset(_dataset(server.url, server.body, sha256="0" * 64), tmp_path)

    assert list(tmp_path.glob("catalog-*.csv.gz*")) == []


def test_a_download_over_the_size_limit_stops(server, tmp_path):
    with pytest.raises(CatalogError, match="larger than the 10 bytes"):
        download_dataset(_dataset(server.url, server.body, size_bytes=10), tmp_path)

    assert list(tmp_path.glob("catalog-*.csv.gz*")) == []


def test_a_download_timeout_stops_with_a_clear_message(tmp_path):
    class TimingOut(requests.Session):
        def get(self, *args, **kwargs):
            msg = "read timed out"
            raise requests.Timeout(msg)

    dataset = _dataset("https://example.org/catalog.csv.gz", b"x")

    with pytest.raises(CatalogError, match=r"read timed out.*run the command again"):
        download_dataset(dataset, tmp_path, session=TimingOut())


class _Session:
    """Records what the import writes, without a database."""

    def __init__(self, *, locked: bool = True):
        self.locked = locked
        self.statements: list[tuple[object, object]] = []
        self.committed = False

    async def scalar(self, statement, params=None):
        return self.locked

    async def execute(self, statement, params=None):
        self.statements.append((statement, params))

    @contextlib.asynccontextmanager
    async def begin(self):
        yield
        self.committed = True

    def inserted(self) -> list[dict]:
        return [row for _, rows in self.statements[1:] for row in rows]


async def test_the_import_replaces_the_catalog_in_batches(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "INSERT_BATCH", 2)
    rows = [EMPTY_ROW | {"wikidata_id": f"Q{n}"} for n in range(1, 6)]
    db = _Session()

    count = await import_catalog(db, _write(tmp_path, rows))

    assert count == 5
    first, _ = db.statements[0]
    assert str(first) == str(delete(CatalogSong))
    assert [len(batch) for _, batch in db.statements[1:]] == [2, 2, 1]
    assert [row["wikidata_id"] for row in db.inserted()] == [
        "Q1",
        "Q2",
        "Q3",
        "Q4",
        "Q5",
    ]


async def test_the_import_adds_the_lookup_keys(tmp_path):
    db = _Session()

    await import_catalog(db, _write(tmp_path, [ROW, EMPTY_ROW]))

    keys = [(row["title_key"], row["artist_keys"]) for row in db.inserted()]
    assert keys == [
        ("amazing grace", ["judy collins", "joan baez", "judy collins joan baez"]),
        ("x", []),
    ]


async def test_a_duplicate_song_refuses_the_file(tmp_path):
    with pytest.raises(CatalogError, match="lists Q2 more than once"):
        await import_catalog(_Session(), _write(tmp_path, [EMPTY_ROW, EMPTY_ROW]))


async def test_a_file_without_songs_does_not_empty_the_catalog(tmp_path):
    # The caller rolls back on the error, which undoes the delete.
    with pytest.raises(CatalogError, match="contains no songs"):
        await import_catalog(_Session(), _write(tmp_path, []))


async def test_a_second_import_at_the_same_time_is_refused(tmp_path):
    db = _Session(locked=False)

    with pytest.raises(CatalogError, match="Another catalog import is running"):
        await import_catalog(db, _write(tmp_path, [ROW]))

    assert db.statements == []


@pytest.fixture
def cli_env(server, tmp_path, monkeypatch):
    """The command with a synthetic pinned dataset and a fake database."""
    monkeypatch.setattr(catalog, "PINNED_DATASET", _dataset(server.url, server.body))
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path / "cache")
    db = _Session()

    @contextlib.asynccontextmanager
    async def session_factory():
        yield db

    monkeypatch.setattr(cli, "async_session_factory", session_factory)
    return db


def test_the_command_downloads_and_imports_in_one_transaction(cli_env, capsys):
    assert cli.main(["import"]) == 0

    assert "Imported 1 songs from the song catalog 2026-12-01." in (
        capsys.readouterr().out
    )
    assert cli_env.committed
    assert [row["wikidata_id"] for row in cli_env.inserted()] == ["Q1"]


def test_the_command_reports_a_failed_download(cli_env, server, capsys):
    server.status = 404

    assert cli.main(["import"]) == 1

    assert "answered HTTP 404" in capsys.readouterr().err
    assert cli_env.statements == []


def test_the_command_reports_a_missing_pin(cli_env, monkeypatch, capsys):
    monkeypatch.setattr(catalog, "PINNED_DATASET", None)

    assert cli.main(["import"]) == 1

    assert "no song catalog pinned yet" in capsys.readouterr().err


DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
needs_postgres = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


@needs_postgres
async def test_a_refresh_replaces_rows_and_a_failure_keeps_them(tmp_path):
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    first = tmp_path / "first"
    second = tmp_path / "second"
    broken = tmp_path / "broken"
    for directory in (first, second, broken):
        directory.mkdir()

    async def titles() -> dict[str, str]:
        async with session_factory() as db:
            rows = await db.execute(select(CatalogSong.wikidata_id, CatalogSong.title))
            return dict(rows.all())

    async def run(path: Path) -> int:
        async with session_factory() as db, db.begin():
            return await import_catalog(db, path)

    try:
        assert await run(_write(first, [ROW, EMPTY_ROW])) == 2
        assert await titles() == {"Q1": "Amazing Grace", "Q2": "X"}
        async with session_factory() as db:
            stored = await db.scalar(
                select(CatalogSong).where(CatalogSong.wikidata_id == "Q1")
            )
            assert stored.genres == ["folk", "gospel"]
            assert stored.musicbrainz_recording_id == uuid.UUID(MBID)

        # A refresh replaces the rows instead of adding duplicates.
        assert await run(_write(second, [ROW | {"title": "Renamed"}])) == 1
        assert await titles() == {"Q1": "Renamed"}

        # A file that breaks halfway leaves the catalog as it was.
        rows = [EMPTY_ROW | {"wikidata_id": f"Q{n}"} for n in range(3, 2003)]
        with pytest.raises(CatalogError, match="title is empty"):
            await run(_write(broken, [*rows, EMPTY_ROW | {"title": ""}]))
        assert await titles() == {"Q1": "Renamed"}
    finally:
        async with session_factory() as db:
            async with db.begin():
                await db.execute(delete(CatalogSong))
            assert await db.scalar(select(func.count()).select_from(CatalogSong)) == 0
        await engine.dispose()
