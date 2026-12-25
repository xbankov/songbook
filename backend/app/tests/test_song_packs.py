"""Song pack definitions, download and import (#253).

Every pack in these tests is synthetic: no real collection is downloaded or
stored in the repository.
"""

import contextlib
import fcntl
import hashlib
import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import pytest

from app import song_packs as cli
from app.models.song import Song, SongSource, SongVersion
from app.models.tag import Tag
from app.services import downloads, song_packs
from app.services.batch_import import BatchImportError
from app.services.song_packs import (
    PackDefinition,
    PackError,
    download_pack,
    get_pack,
    import_pack,
    load_packs,
    preview_pack,
)

SONGS = {
    "pack/first.cho": "{title: First Song}\n{artist: Test Band}\n[G]La la [C]la",
    "pack/second.cho": "{title: Second Song}\n{artist: Test Band}\n[D]Hey [A]hey",
    "pack/broken.cho": "{title: Broken}\n[R:] not a chord",
}


def _zip_bytes(members: dict[str, str] = SONGS) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return buffer.getvalue()


class PackServer:
    """A local HTTP server for one synthetic pack archive.

    It answers range requests like a real file server, can cut a download
    short after some bytes or send the wrong range, and records the headers
    of every request.
    """

    def __init__(self, body: bytes):
        self.body = body
        self.status: int | None = None
        self.ranges = True
        self.cut_after: int | None = None
        # Where the 206 reply says its range starts, instead of the request.
        self.range_start: int | None = None
        self.requests: list[dict[str, str]] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                server.requests.append(dict(self.headers))
                if server.status is not None:
                    self.send_response(server.status)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start = 0
                requested = self.headers.get("Range")
                if requested and server.ranges:
                    start = int(requested.removeprefix("bytes=").rstrip("-"))
                    if start >= len(server.body):
                        self.send_response(416)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    self.send_response(206)
                    sent = start if server.range_start is None else server.range_start
                    self.send_header(
                        "Content-Range",
                        f"bytes {sent}-{len(server.body) - 1}/{len(server.body)}",
                    )
                else:
                    self.send_response(200)
                part = server.body[start:]
                self.send_header("Content-Length", str(len(part)))
                self.end_headers()
                if server.cut_after is not None:
                    self.wfile.write(part[: server.cut_after])
                    server.cut_after = None
                    self.close_connection = True
                    return
                self.wfile.write(part)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/pack.zip"
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, args=(0.05,), daemon=True
        )
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    pack_server = PackServer(_zip_bytes())
    yield pack_server
    pack_server.close()


def _pack(server: PackServer, **overrides) -> PackDefinition:
    values = {
        "id": "test-pack",
        "name": "Test pack",
        "url": server.url,
        "format": "zip",
        "parser": "batch",
        "licence": "Synthetic songs written for the tests.",
        "size_bytes": len(server.body),
    }
    values.update(overrides)
    return PackDefinition(**values)


def _definition(**overrides) -> dict:
    values = {
        "id": "test-pack",
        "name": "Test pack",
        "url": "https://example.org/songs.zip",
        "format": "zip",
        "parser": "batch",
        "licence": "Synthetic songs written for the tests.",
        "size_bytes": 10_000,
    }
    values.update(overrides)
    return values


def _write(directory, values: dict, name: str | None = None) -> None:
    (directory / f"{name or values['id']}.json").write_text(json.dumps(values))


def test_definitions_load_by_id(tmp_path):
    _write(tmp_path, _definition())
    _write(tmp_path, _definition(id="other", name="Other"))

    packs = load_packs(tmp_path)

    assert list(packs) == ["other", "test-pack"]
    assert packs["test-pack"].name == "Test pack"
    assert packs["test-pack"].sha256 is None


def test_the_repository_definitions_are_valid():
    for pack in load_packs().values():
        assert pack.licence


def test_an_id_that_does_not_match_the_file_name_is_rejected(tmp_path):
    _write(tmp_path, _definition(), name="renamed")

    with pytest.raises(PackError, match="must match the file name"):
        load_packs(tmp_path)


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "ftp://example.org/songs.zip"},
        {"url": "file:///etc/passwd"},
        {"url": "https://example.org/a b.zip"},
        {"format": "rar"},
        {"parser": "pdf"},
        {"licence": "   "},
        {"size_bytes": 0},
        {"sha256": "abc"},
        {"id": "Bad_Id"},
        {"unknown": "field"},
    ],
)
def test_an_invalid_definition_names_the_file(tmp_path, overrides):
    _write(tmp_path, _definition(**overrides), name="test-pack")

    with pytest.raises(PackError, match=r"Invalid pack definition test-pack\.json"):
        load_packs(tmp_path)


def test_a_definition_that_is_not_json_names_the_file(tmp_path):
    (tmp_path / "broken.json").write_text("{")

    with pytest.raises(
        PackError, match=r"Cannot read the pack definition broken\.json"
    ):
        load_packs(tmp_path)


def test_an_unknown_pack_lists_the_available_ones(tmp_path):
    _write(tmp_path, _definition())

    with pytest.raises(PackError, match="available: test-pack"):
        get_pack("missing", tmp_path)


def test_definitions_dir_ships_with_the_app():
    assert song_packs.DEFINITIONS_DIR.is_dir()


def test_a_pack_downloads_once_with_an_identifying_user_agent(server, tmp_path):
    pack = _pack(server)

    archive = download_pack(pack, tmp_path)
    again = download_pack(pack, tmp_path)

    assert archive == again == tmp_path / "test-pack.zip"
    assert archive.read_bytes() == server.body
    assert len(server.requests) == 1
    assert server.requests[0]["User-Agent"].startswith("Songbook/")
    assert not (tmp_path / "test-pack.zip.part").exists()


def test_an_interrupted_download_resumes_where_it_stopped(
    server, tmp_path, monkeypatch
):
    monkeypatch.setattr(downloads, "CHUNK_BYTES", 16)
    pack = _pack(server)
    server.cut_after = 100

    with pytest.raises(PackError, match="run the command again to resume"):
        download_pack(pack, tmp_path)
    # Only whole chunks reach the disk: 6 x 16 of the 100 bytes sent.
    assert (tmp_path / "test-pack.zip.part").stat().st_size == 96

    archive = download_pack(pack, tmp_path)

    assert archive.read_bytes() == server.body
    assert server.requests[-1]["Range"] == "bytes=96-"


def test_a_reply_with_the_wrong_range_deletes_the_partial_file(server, tmp_path):
    (tmp_path / "test-pack.zip.part").write_bytes(server.body[:50])
    server.range_start = 0

    with pytest.raises(PackError, match="wrong part of the song pack test-pack"):
        download_pack(_pack(server), tmp_path)

    assert server.requests[-1]["Range"] == "bytes=50-"
    assert list(tmp_path.glob("test-pack.zip*")) == []


def test_a_server_without_ranges_restarts_the_download(server, tmp_path):
    (tmp_path / "test-pack.zip.part").write_bytes(b"stale bytes")
    server.ranges = False

    archive = download_pack(_pack(server), tmp_path)

    assert archive.read_bytes() == server.body


def test_a_complete_partial_file_is_kept(server, tmp_path):
    (tmp_path / "test-pack.zip.part").write_bytes(server.body)

    archive = download_pack(_pack(server), tmp_path)

    assert archive.read_bytes() == server.body
    assert server.requests[-1]["Range"] == f"bytes={len(server.body)}-"


def test_a_download_larger_than_the_definition_is_refused(server, tmp_path):
    with pytest.raises(PackError, match="larger than the 10 bytes"):
        download_pack(_pack(server, size_bytes=10), tmp_path)

    assert list(tmp_path.glob("test-pack.zip*")) == []


def test_a_checksum_mismatch_is_refused(server, tmp_path):
    with pytest.raises(PackError, match="does not match the checksum"):
        download_pack(_pack(server, sha256="0" * 64), tmp_path)

    assert list(tmp_path.glob("test-pack.zip*")) == []


def test_a_matching_checksum_is_accepted(server, tmp_path):
    digest = hashlib.sha256(server.body).hexdigest()

    archive = download_pack(_pack(server, sha256=digest), tmp_path)

    assert archive.is_file()


def test_a_download_that_is_not_a_zip_is_not_cached(tmp_path):
    page = PackServer(b"<html><body>Please log in</body></html>")
    try:
        with pytest.raises(PackError, match="not a complete zip archive"):
            download_pack(_pack(page, size_bytes=10_000), tmp_path)
    finally:
        page.close()

    assert list(tmp_path.glob("test-pack.zip*")) == []


def test_a_truncated_zip_is_not_cached(server, tmp_path):
    # The server reports the leftover partial file as complete (416), but
    # it was cut short; it must still be checked before it is cached.
    server.body = server.body[:-30]
    (tmp_path / "test-pack.zip.part").write_bytes(server.body)

    with pytest.raises(PackError, match="not a complete zip archive"):
        download_pack(_pack(server, size_bytes=10_000), tmp_path)

    assert list(tmp_path.glob("test-pack.zip*")) == []

    server.body = _zip_bytes()
    archive = download_pack(_pack(server), tmp_path)
    assert archive.read_bytes() == server.body


def test_an_http_error_is_reported(server, tmp_path):
    server.status = 404

    with pytest.raises(PackError, match="answered HTTP 404"):
        download_pack(_pack(server), tmp_path)

    assert not (tmp_path / "test-pack.zip").exists()


def test_an_unreachable_server_is_reported(tmp_path):
    pack = PackDefinition(
        id="test-pack",
        name="Test pack",
        url="http://127.0.0.1:9/pack.zip",
        format="zip",
        parser="batch",
        licence="Synthetic.",
        size_bytes=10,
    )

    with pytest.raises(PackError, match="Downloading the song pack test-pack failed"):
        download_pack(pack, tmp_path)


def test_a_running_download_blocks_a_second_one(server, tmp_path):
    with (tmp_path / "test-pack.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        with pytest.raises(PackError, match="already being downloaded"):
            download_pack(_pack(server), tmp_path)


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _Session:
    """Just enough of an AsyncSession for the pack import."""

    def __init__(self, existing: list[tuple[str, str]] | None = None):
        self.existing = existing or []
        self.added: list = []
        self.committed = False

    async def execute(self, *args, **kwargs):
        return _Result(self.existing)

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        for obj in self.added:
            if obj.id is None:
                obj.id = uuid4()

    @contextlib.asynccontextmanager
    async def begin(self):
        yield
        self.committed = True

    def of(self, kind):
        return [obj for obj in self.added if isinstance(obj, kind)]


@pytest.fixture(autouse=True)
def _fake_tags(monkeypatch):
    async def resolve_tags(db, names):
        return [Tag(id=uuid4(), name=name) for name in names]

    monkeypatch.setattr(song_packs, "resolve_tags", resolve_tags)


async def _preview(server, tmp_path, db):
    archive = download_pack(_pack(server), tmp_path)
    return await preview_pack(db, archive)


async def test_the_dry_run_counts_songs_duplicates_and_failures(server, tmp_path):
    db = _Session([("first   song", "TEST BAND")])

    entries = await _preview(server, tmp_path, db)

    assert [entry.filename for entry in entries] == [
        "first.cho",
        "second.cho",
        "broken.cho",
    ]
    assert [entry.duplicate for entry in entries] == [True, False, False]
    assert entries[2].error == "Could not read the song in this file."
    assert db.added == []


async def test_the_import_skips_duplicates_and_records_the_pack(server, tmp_path):
    db = _Session([("First Song", "Test Band")])
    entries = await _preview(server, tmp_path, db)
    pack = _pack(server)

    result = await import_pack(db, pack, entries, {0, 1, 2})

    assert [song.title for song in result.imported] == ["Second Song"]
    assert [(entry.index, reason) for entry, reason in result.skipped] == [
        (0, song_packs.DUPLICATE_REASON),
        (2, "Could not read the song in this file."),
    ]
    [song] = db.of(Song)
    assert [tag.name for tag in song.tags] == ["Test pack"]
    assert song.metadata_ == {
        "imported_from": f"{server.url}#second.cho",
        "song_pack": "test-pack",
    }
    [source] = db.of(SongSource)
    assert source.song_id == song.id
    assert source.source_type == "song-pack"
    assert source.source_url == f"{server.url}#second.cho"
    assert source.content_hash == hashlib.sha256(song.body.encode()).hexdigest()
    [version] = db.of(SongVersion)
    assert (version.song_id, version.version, version.body) == (song.id, 1, song.body)


async def test_duplicates_import_when_the_user_chooses_so(server, tmp_path):
    db = _Session([("First Song", "Test Band")])
    entries = await _preview(server, tmp_path, db)

    result = await import_pack(
        db, _pack(server), entries, {0, 1}, include_duplicates=True
    )

    assert [song.title for song in result.imported] == ["First Song", "Second Song"]
    assert result.skipped == []


async def test_only_the_selected_songs_are_imported(server, tmp_path):
    db = _Session()
    entries = await _preview(server, tmp_path, db)

    result = await import_pack(db, _pack(server), entries, {1})

    assert [song.title for song in result.imported] == ["Second Song"]
    assert result.skipped == []
    assert len(db.of(Song)) == 1


async def test_an_archive_over_the_file_limit_is_refused(server, tmp_path, monkeypatch):
    monkeypatch.setattr(song_packs, "MAX_PACK_FILES", 2)

    with pytest.raises(BatchImportError, match="too many files"):
        await _preview(server, tmp_path, _Session())


@pytest.fixture
def cli_env(server, tmp_path, monkeypatch):
    """The command line tool with one synthetic pack and a fake database."""
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    (definitions / "test-pack.json").write_text(_pack(server).model_dump_json())
    monkeypatch.setattr(song_packs, "DEFINITIONS_DIR", definitions)
    monkeypatch.setattr(song_packs, "CACHE_DIR", tmp_path / "cache")
    db = _Session([("First Song", "Test Band")])

    @contextlib.asynccontextmanager
    async def session_factory():
        yield db

    monkeypatch.setattr(cli, "async_session_factory", session_factory)
    return db


def test_the_command_lists_the_packs(cli_env, capsys):
    assert cli.main(["list"]) == 0

    out = capsys.readouterr().out
    assert "test-pack: Test pack" in out
    assert "Licence: Synthetic songs written for the tests." in out


def test_the_command_dry_run_saves_nothing(cli_env, capsys):
    assert cli.main(["dry-run", "test-pack"]) == 0

    out = capsys.readouterr().out
    assert "First Song - Test Band  [duplicate]" in out
    assert "FAILED: Could not read the song in this file." in out
    assert "3 files: 1 new songs, 1 duplicates, 1 failed to parse." in out
    assert cli_env.added == []


def test_the_command_imports_in_one_transaction(cli_env, capsys):
    assert cli.main(["import", "test-pack"]) == 0

    out = capsys.readouterr().out
    assert "Imported 1 songs from Test pack; skipped 2." in out
    assert cli_env.committed
    assert [song.title for song in cli_env.of(Song)] == ["Second Song"]


def test_the_command_reports_an_unknown_pack(cli_env, capsys):
    assert cli.main(["dry-run", "missing"]) == 1

    assert "Unknown song pack 'missing'" in capsys.readouterr().err


def test_the_command_reports_a_bad_selection(cli_env, capsys):
    assert cli.main(["import", "test-pack", "--select", "x"]) == 1

    assert "Invalid selection." in capsys.readouterr().err
    assert cli_env.of(Song) == []
