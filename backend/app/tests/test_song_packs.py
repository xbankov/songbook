"""Song pack definitions, download and import (#253).

Every pack in these tests is synthetic: no real collection is downloaded or
stored in the repository.
"""

import fcntl
import hashlib
import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from app.services import song_packs
from app.services.song_packs import (
    PackDefinition,
    PackError,
    download_pack,
    get_pack,
    load_packs,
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
    short after some bytes, and records the headers of every request.
    """

    def __init__(self, body: bytes):
        self.body = body
        self.status: int | None = None
        self.ranges = True
        self.cut_after: int | None = None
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
                    self.send_header(
                        "Content-Range",
                        f"bytes {start}-{len(server.body) - 1}/{len(server.body)}",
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
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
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

    with pytest.raises(PackError, match="Invalid pack definition test-pack.json"):
        load_packs(tmp_path)


def test_a_definition_that_is_not_json_names_the_file(tmp_path):
    (tmp_path / "broken.json").write_text("{")

    with pytest.raises(PackError, match="Cannot read the pack definition broken.json"):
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
    monkeypatch.setattr(song_packs, "CHUNK_BYTES", 16)
    pack = _pack(server)
    server.cut_after = 100

    with pytest.raises(PackError, match="run the command again to resume"):
        download_pack(pack, tmp_path)
    # Only whole chunks reach the disk: 6 x 16 of the 100 bytes sent.
    assert (tmp_path / "test-pack.zip.part").stat().st_size == 96

    archive = download_pack(pack, tmp_path)

    assert archive.read_bytes() == server.body
    assert server.requests[-1]["Range"] == "bytes=96-"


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
    with open(tmp_path / "test-pack.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        with pytest.raises(PackError, match="already being downloaded"):
            download_pack(_pack(server), tmp_path)
