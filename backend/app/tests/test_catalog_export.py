"""Building the song catalog file from Wikidata.

The query service is replaced by a fake session that answers from fixtures;
nothing is fetched from the internet.
"""

import hashlib
import json
import re
from pathlib import Path

import pytest
import requests

from app import catalog as cli
from app.services import catalog_export
from app.services.catalog import COLUMNS, read_rows
from app.services.catalog_export import (
    DETAIL_BATCH,
    MAX_ATTEMPTS,
    SEPARATOR,
    ExportError,
    export_catalog,
    run_query,
    write_catalog,
)

ENTITY = "http://www.wikidata.org/entity/"
MBID = "5b11f4ce-a62d-471e-81fc-a69a8278c7da"


def _response(status: int, body: object = None, headers=None) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = (
        body if isinstance(body, bytes) else json.dumps(body or {}).encode()
    )
    response.headers.update(headers or {})
    return response


def _result(*rows: dict[str, str]) -> dict:
    return {
        "results": {
            "bindings": [
                {name: {"type": "literal", "value": value} for name, value in r.items()}
                for r in rows
            ]
        }
    }


class FakeWikidata(requests.Session):
    """Answers item lists and detail batches from in-memory songs."""

    def __init__(self, spotify: list[str], youtube: list[str], details: dict):
        super().__init__()
        self.spotify = spotify
        self.youtube = youtube
        self.details = details
        self.queries: list[str] = []
        self.replies: list[requests.Response | Exception] = []

    def post(self, url, data=None, headers=None, timeout=None, **kwargs):
        assert url == catalog_export.SPARQL_URL
        assert timeout == catalog_export.QUERY_TIMEOUT
        assert headers["User-Agent"].startswith("Songbook/")
        query = data["query"]
        self.queries.append(query)
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        if "wdt:P2207 [] }" in query:
            return _response(
                200, _result(*({"item": ENTITY + q} for q in self.spotify))
            )
        if "wdt:P1651 [] ; wdt:P175 []" in query:
            return _response(
                200, _result(*({"item": ENTITY + q} for q in self.youtube))
            )
        rows = [
            {"item": ENTITY + item} | values
            for item, values in self.details.items()
            if f"wd:{item} " in query + " "
        ]
        return _response(200, _result(*rows))


SONGS = {
    "Q10": {
        "songTitle": "Amazing Grace",
        "artists": f"Joan Baez{SEPARATOR}Judy Collins",
        "year": "1970",
        "genres": f"gospel{SEPARATOR}folk|country",
        "spotifyId": "4uLU6hMCjMI75M1A2tKUQC",
        "isrcCode": "USABC7000001",
        "recordingId": MBID,
        "articles": "12",
    },
    "Q2": {"songTitle": "Cielito lindo", "youtubeId": "CDdvReNKKuk", "articles": "3"},
    # Wikidata holds a malformed Spotify ID for this one.
    "Q3": {"songTitle": "Broken", "spotifyId": "not-an-id", "articles": "0"},
}


def _rows(path: Path) -> list[dict]:
    return list(read_rows(path))


def test_the_export_writes_every_valid_song_once(tmp_path):
    session = FakeWikidata(["Q10", "Q3", "Q2"], ["Q2"], SONGS)
    path = tmp_path / "catalog.csv.gz"

    result = export_catalog(path, session, sleep=lambda _: None)

    rows = _rows(path)
    assert [row["wikidata_id"] for row in rows] == ["Q2", "Q10"]
    grace = rows[1]
    assert grace["artist"] == "Joan Baez; Judy Collins"
    assert grace["genres"] == ["folk/country", "gospel"]
    assert grace["release_year"] == 1970
    assert grace["popularity"] == 12
    assert rows[0]["youtube_video_id"] == "CDdvReNKKuk"
    assert result.rows == 2
    assert result.skipped == {"spotify_track_id is not valid": 1}
    body = path.read_bytes()
    assert result.size_bytes == len(body)
    assert result.sha256 == hashlib.sha256(body).hexdigest()
    assert not list(tmp_path.glob("*.part"))


def test_the_same_data_gives_the_same_checksum(tmp_path):
    first = export_catalog(
        tmp_path / "a.csv.gz", FakeWikidata(["Q10"], [], SONGS), lambda _: None
    )
    second = export_catalog(
        tmp_path / "b.csv.gz", FakeWikidata(["Q10"], [], SONGS), lambda _: None
    )
    assert first.sha256 == second.sha256


def test_details_are_fetched_in_batches(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog_export, "DETAIL_BATCH", 2)
    ids = [f"Q{n}" for n in range(1, 6)]
    songs = {q: {"songTitle": f"Song {q}", "articles": "1"} for q in ids}
    session = FakeWikidata(ids, [], songs)

    result = export_catalog(tmp_path / "c.csv.gz", session, lambda _: None)

    assert result.rows == 5
    # Two item lists, then three batches of at most two songs.
    assert len(session.queries) == 5
    assert DETAIL_BATCH > 2


def test_a_busy_service_is_retried_after_its_wait(monkeypatch):
    session = FakeWikidata(["Q2"], [], SONGS)
    session.replies = [
        _response(429, b"slow down", {"Retry-After": "7"}),
        requests.ConnectionError("reset"),
    ]
    waits: list[float] = []

    rows = run_query(
        session, "SELECT DISTINCT ?item WHERE { ?item wdt:P2207 [] }", waits.append
    )

    assert rows == [{"item": ENTITY + "Q2"}]
    assert waits == [7.0, 20.0]


def test_the_retries_have_a_limit():
    session = FakeWikidata([], [], {})
    session.replies = [_response(503, b"down")] * MAX_ATTEMPTS
    waits: list[float] = []

    with pytest.raises(ExportError, match=f"failed {MAX_ATTEMPTS} times.*HTTP 503"):
        run_query(session, "SELECT 1", waits.append)
    assert len(waits) == MAX_ATTEMPTS - 1


def test_a_refused_query_stops_at_once():
    session = FakeWikidata([], [], {})
    session.replies = [_response(400, b"MalformedQueryException")]

    with pytest.raises(ExportError, match="HTTP 400: MalformedQueryException"):
        run_query(session, "SELECT", lambda _: pytest.fail("no retry"))


@pytest.mark.parametrize(
    "body",
    [b"<html>not json</html>", json.dumps({"head": {}}).encode(), b"[1]"],
)
def test_a_reply_that_is_not_a_sparql_result_is_refused(body):
    session = FakeWikidata([], [], {})
    session.replies = [_response(200, body)]

    with pytest.raises(ExportError, match="not a SPARQL JSON result"):
        run_query(session, "SELECT 1", lambda _: None)


def test_an_oversized_reply_is_refused(monkeypatch):
    monkeypatch.setattr(catalog_export, "MAX_RESPONSE_BYTES", 10)
    session = FakeWikidata([], [], {})
    session.replies = [_response(200, _result({"item": ENTITY + "Q1"}))]

    with pytest.raises(ExportError, match="larger than 10 bytes"):
        run_query(session, "SELECT 1", lambda _: None)


def test_an_unexpected_item_is_refused(tmp_path):
    session = FakeWikidata([], [], {})
    session.replies = [_response(200, _result({"item": "http://example.com/Q1"}))]

    with pytest.raises(ExportError, match="unexpected item"):
        export_catalog(tmp_path / "x.csv.gz", session, lambda _: None)


def _fields(**values: str) -> list[str]:
    row = dict.fromkeys(COLUMNS, "") | values
    return [row[column] for column in COLUMNS]


def test_an_export_without_valid_songs_keeps_the_previous_file(tmp_path):
    path = tmp_path / "catalog.csv.gz"
    path.write_bytes(b"previous")

    with pytest.raises(ExportError, match="no songs"):
        write_catalog([_fields(wikidata_id="Q1")], path)
    assert path.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.part"))


def test_an_export_over_the_size_limit_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog_export, "MAX_DATASET_BYTES", 10)
    path = tmp_path / "catalog.csv.gz"

    with pytest.raises(ExportError, match="more than the 10 bytes"):
        write_catalog([_fields(wikidata_id="Q1", title="A")], path)
    assert not path.exists()
    assert not list(tmp_path.glob("*.part"))


def test_a_song_listed_twice_stops_the_export(tmp_path):
    path = tmp_path / "catalog.csv.gz"
    row = _fields(wikidata_id="Q1", title="A")

    with pytest.raises(ExportError, match="Q1 would be exported twice"):
        write_catalog([row, row], path)
    assert not path.exists()


def test_the_command_prints_the_size_and_checksum(tmp_path, monkeypatch, capsys):
    def fake_export(path: Path) -> catalog_export.ExportResult:
        return write_catalog([_fields(wikidata_id="Q1", title="A")], path)

    monkeypatch.setattr(cli, "export_catalog", fake_export)
    path = tmp_path / "catalog.csv.gz"

    assert cli.main(["export", str(path)]) == 0

    out = capsys.readouterr().out
    assert "Wrote 1 songs" in out
    assert f"sha256: {hashlib.sha256(path.read_bytes()).hexdigest()}" in out
    assert f"size_bytes: {path.stat().st_size}" in out


def test_the_command_reports_a_failed_export(tmp_path, monkeypatch, capsys):
    def failing_export(path: Path) -> catalog_export.ExportResult:
        msg = "The Wikidata query failed 4 times."
        raise ExportError(msg)

    monkeypatch.setattr(cli, "export_catalog", failing_export)

    assert cli.main(["export", str(tmp_path / "c.csv.gz")]) == 1
    assert "error: The Wikidata query failed 4 times." in capsys.readouterr().err


def test_query_results_do_not_reuse_a_variable_name():
    # The query service crashes on "(MIN(?x) AS ?x)".
    select, where = catalog_export.DETAIL_QUERY.split("WHERE", 1)
    for name in re.findall(r"AS \?(\w+)\)", select):
        assert f"?{name} " not in where
        assert f"?{name})" not in where


def test_a_server_error_names_the_exception_not_the_query():
    session = FakeWikidata([], [], {})
    body = b"SPARQL-QUERY: queryStr=SELECT ...\njava.lang.StackOverflowError\n\tat x"
    session.replies = [_response(400, body)]

    with pytest.raises(ExportError, match=r"HTTP 400: java\.lang\.StackOverflowError$"):
        run_query(session, "SELECT 1", lambda _: None)
