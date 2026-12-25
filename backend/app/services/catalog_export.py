"""Build the song catalog file from Wikidata, for maintainers.

Maintainers run this to make a new catalog release: it asks the public
Wikidata query service for songs with a Spotify track ID (P2207), or with a
YouTube video ID (P1651) and a performer, and writes the gzip CSV that
`app.services.catalog` imports. The file is then attached to a GitHub
release and pinned by its size and SHA-256.

The query service stops every query after 60 seconds, so one query cannot
collect all songs. The export first lists the matching items, which is
fast, then fetches their details in small batches.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import TYPE_CHECKING

import requests

from app.services.catalog import (
    COLUMNS,
    MAX_DATASET_BYTES,
    CatalogError,
    parse_row,
    read_rows,
)
from app.services.downloads import USER_AGENT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator
    from pathlib import Path

logger = logging.getLogger(__name__)

SPARQL_URL = "https://query.wikidata.org/sparql"
# The server gives up after 60 seconds; wait a little longer for its answer.
QUERY_TIMEOUT = (10, 90)
MAX_ATTEMPTS = 4
MAX_RETRY_WAIT = 120
# Big enough to keep the number of queries low, small enough that one batch
# answers in a few seconds.
DETAIL_BATCH = 300
# Wikidata never sends this much for one query; a bigger reply is refused.
MAX_RESPONSE_BYTES = 64 * 1024**2
RETRY_STATUSES = {429, 500, 502, 503, 504}

# Kinds of items that are songs. Albums, films and music videos also have
# YouTube IDs and performers, so the YouTube list keeps only these.
SONG_CLASSES = (
    "Q134556",  # single
    "Q105543609",  # musical work/composition
    "Q7366",  # song
    "Q55850593",  # music track with vocals
    "Q7302866",  # audio track
    "Q55850643",  # music track without lyrics
)
ITEM_QUERIES = (
    "SELECT DISTINCT ?item WHERE { ?item wdt:P2207 [] }",
    (
        "SELECT DISTINCT ?item WHERE { "
        f"VALUES ?class {{ {' '.join(f'wd:{q}' for q in SONG_CLASSES)} }} "
        "?item wdt:P1651 [] ; wdt:P175 [] ; wdt:P31 ?class }"
    ),
)
# Separates the names of several performers or genres in one query result;
# a control character cannot appear in a name. The query spells it as a
# SPARQL escape, because the service fails on the raw character.
SEPARATOR = "\u001f"
SPARQL_SEPARATOR = "\\u001F"
# Labels prefer English, then the language-neutral "mul" label. Several
# values of one property are reduced with MIN, so the same data always gives
# the same file. Each result needs a name not used inside the query: the
# service crashes on "(MIN(?x) AS ?x)".
DETAIL_QUERY = """
SELECT ?item
  (MIN(?title) AS ?songTitle)
  (GROUP_CONCAT(DISTINCT ?performerName; separator="{sep}") AS ?artists)
  (MIN(YEAR(?date)) AS ?year)
  (GROUP_CONCAT(DISTINCT ?genreName; separator="{sep}") AS ?genres)
  (MIN(?spotify) AS ?spotifyId)
  (MIN(?youtube) AS ?youtubeId)
  (MIN(?isrc) AS ?isrcCode)
  (MIN(?mbid) AS ?recordingId)
  (MIN(?sitelinks) AS ?articles)
WHERE {{
  VALUES ?item {{ {items} }}
  ?item wikibase:sitelinks ?sitelinks .
  OPTIONAL {{ ?item rdfs:label ?en FILTER(LANG(?en) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?mul FILTER(LANG(?mul) = "mul") }}
  OPTIONAL {{ ?item wdt:P1476 ?official }}
  BIND(COALESCE(?en, ?mul, STR(?official)) AS ?title)
  OPTIONAL {{
    ?item wdt:P175 ?performer .
    OPTIONAL {{ ?performer rdfs:label ?pen FILTER(LANG(?pen) = "en") }}
    OPTIONAL {{ ?performer rdfs:label ?pmul FILTER(LANG(?pmul) = "mul") }}
    BIND(COALESCE(?pen, ?pmul) AS ?performerName)
  }}
  OPTIONAL {{ ?item wdt:P577 ?date }}
  OPTIONAL {{
    ?item wdt:P136 ?genre .
    ?genre rdfs:label ?genreName FILTER(LANG(?genreName) = "en")
  }}
  OPTIONAL {{ ?item wdt:P2207 ?spotify }}
  OPTIONAL {{ ?item wdt:P1651 ?youtube }}
  OPTIONAL {{ ?item wdt:P1243 ?isrc }}
  OPTIONAL {{ ?item wdt:P4404 ?mbid }}
}}
GROUP BY ?item
"""
ERROR_LINE = re.compile(r"^\S*(?:Exception|Error)\b.*$", re.MULTILINE)
ENTITY_URI = re.compile(r"http://www\.wikidata\.org/entity/(Q[1-9][0-9]{0,14})")


class ExportError(Exception):
    """The catalog export cannot be built; shown to the maintainer."""


@dataclass
class ExportResult:
    rows: int
    size_bytes: int
    sha256: str
    # Why songs were left out, with how many each time.
    skipped: Counter[str] = field(default_factory=Counter)


def run_query(
    session: requests.Session,
    query: str,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, str]]:
    """The query's result rows as {variable: value}; unbound variables left out.

    Retries a few times when the service is busy or the connection fails.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = session.post(
                SPARQL_URL,
                data={"query": query},
                headers={
                    "Accept": "application/sparql-results+json",
                    "User-Agent": USER_AGENT,
                },
                timeout=QUERY_TIMEOUT,
            )
        except (requests.ConnectionError, requests.Timeout) as e:
            problem = f"the request failed ({e})"
            wait = _backoff(attempt)
        else:
            if response.status_code == HTTPStatus.OK:
                return _bindings(response)
            if response.status_code not in RETRY_STATUSES:
                msg = (
                    f"The Wikidata query service answered HTTP "
                    f"{response.status_code}: {_error_text(response)}"
                )
                raise ExportError(msg)
            problem = f"HTTP {response.status_code}: {_error_text(response)}"
            wait = _retry_after(response) or _backoff(attempt)
        if attempt == MAX_ATTEMPTS:
            msg = (
                f"The Wikidata query failed {MAX_ATTEMPTS} times; the last "
                f"time {problem}. Try again later."
            )
            raise ExportError(msg)
        logger.warning(
            "Wikidata query attempt %d failed: %s; retrying in %.0f s",
            attempt,
            problem,
            wait,
        )
        sleep(wait)
    msg = "unreachable"
    raise AssertionError(msg)


def _error_text(response: requests.Response) -> str:
    # The service echoes the whole query before the error; the exception
    # line is what tells what went wrong.
    text = response.text
    match = ERROR_LINE.search(text)
    return (match.group(0) if match else text)[:300]


def _backoff(attempt: int) -> float:
    return float(min(5 * 2**attempt, MAX_RETRY_WAIT))


def _retry_after(response: requests.Response) -> float | None:
    value = response.headers.get("Retry-After", "")
    if not value.isdigit():
        return None
    return float(min(int(value), MAX_RETRY_WAIT))


def _bindings(response: requests.Response) -> list[dict[str, str]]:
    if len(response.content) > MAX_RESPONSE_BYTES:
        msg = f"The Wikidata reply is larger than {MAX_RESPONSE_BYTES} bytes."
        raise ExportError(msg)
    try:
        rows = response.json()["results"]["bindings"]
        return [{name: value["value"] for name, value in row.items()} for row in rows]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        msg = f"The Wikidata reply is not a SPARQL JSON result: {e!r}"
        raise ExportError(msg) from e


def list_items(
    session: requests.Session, sleep: Callable[[float], None] = time.sleep
) -> list[str]:
    """IDs of every song to export, sorted by item number."""
    ids: set[str] = set()
    for query in ITEM_QUERIES:
        for row in run_query(session, query, sleep):
            ids.add(_item_id(row))
    return sorted(ids, key=lambda item: int(item[1:]))


def _item_id(row: dict[str, str]) -> str:
    match = ENTITY_URI.fullmatch(row.get("item", ""))
    if match is None:
        msg = f"Wikidata returned an unexpected item {row!r:.200}."
        raise ExportError(msg)
    return match.group(1)


def fetch_rows(
    session: requests.Session,
    ids: list[str],
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[list[str]]:
    """One catalog CSV row per song, in the order of `ids`."""
    for start in range(0, len(ids), DETAIL_BATCH):
        batch = ids[start : start + DETAIL_BATCH]
        logger.info(
            "Fetching songs %d-%d of %d", start + 1, start + len(batch), len(ids)
        )
        query = DETAIL_QUERY.format(
            sep=SPARQL_SEPARATOR, items=" ".join(f"wd:{item}" for item in batch)
        )
        found = {_item_id(row): row for row in run_query(session, query, sleep)}
        for item in batch:
            # An item deleted or merged since it was listed has no details.
            if item in found:
                yield _csv_row(item, found[item])


def _csv_row(item: str, row: dict[str, str]) -> list[str]:
    values = {
        "wikidata_id": item,
        "title": row.get("songTitle", ""),
        "artist": "; ".join(_names(row.get("artists", ""))),
        "release_year": row.get("year", ""),
        "genres": "|".join(_names(row.get("genres", ""))),
        "spotify_track_id": row.get("spotifyId", ""),
        "youtube_video_id": row.get("youtubeId", ""),
        "isrc": row.get("isrcCode", ""),
        "musicbrainz_recording_id": row.get("recordingId", ""),
        "popularity": row.get("articles", ""),
    }
    return [values[column] for column in COLUMNS]


def _names(joined: str) -> list[str]:
    # The catalog separates genres with "|", so a genre name cannot hold one.
    names = (name.replace("|", "/").strip() for name in joined.split(SEPARATOR))
    return sorted(name for name in names if name)


def write_catalog(rows: Iterable[list[str]], path: Path) -> ExportResult:
    """Write the rows the import accepts to `path`; skip and count the others.

    Wikidata holds some values the catalog refuses, such as a malformed
    Spotify ID or a year in the future. Those songs are left out so one bad
    entry does not stop the release. The finished file is read back with the
    import's own check before it replaces `path`.
    """
    partial = path.with_name(f"{path.name}.part")
    seen: set[str] = set()
    skipped: Counter[str] = Counter()
    try:
        # An empty name and mtime=0 keep the gzip header the same, so equal
        # data gives an equal checksum.
        with (
            partial.open("wb") as file,
            gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as raw,
            io.TextIOWrapper(raw, encoding="utf-8", newline="") as text,
        ):
            writer = csv.writer(text, lineterminator="\n")
            writer.writerow(COLUMNS)
            for fields in rows:
                reason = _rejection(fields)
                if reason is not None:
                    skipped[reason] += 1
                    logger.info("Skipping %s: %s", fields[0], reason)
                    continue
                if fields[0] in seen:
                    # The import refuses a file that lists a song twice.
                    msg = f"{fields[0]} would be exported twice."
                    raise ExportError(msg)
                seen.add(fields[0])
                writer.writerow(fields)
        count = len(seen)
        if count == 0:
            msg = "Wikidata returned no songs the catalog accepts."
            raise ExportError(msg)
        size = partial.stat().st_size
        if size > MAX_DATASET_BYTES:
            msg = (
                f"The export is {size} bytes, more than the {MAX_DATASET_BYTES} "
                "bytes the import accepts."
            )
            raise ExportError(msg)
        checked = sum(1 for _ in read_rows(partial))
        if checked != count:
            msg = f"The export holds {checked} songs after writing {count}."
            raise ExportError(msg)
        digest = _sha256(partial)
        partial.replace(path)
    except CatalogError as e:
        msg = f"The export failed the import's check: {e}"
        raise ExportError(msg) from e
    finally:
        partial.unlink(missing_ok=True)
    return ExportResult(rows=count, size_bytes=size, sha256=digest, skipped=skipped)


def _rejection(fields: list[str]) -> str | None:
    try:
        parse_row(fields)
    except ValueError as e:
        # Strip the value from the message, so the counts group by reason.
        return re.sub(r" '.*?' ", " ", str(e))
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024**2), b""):
            digest.update(chunk)
    return digest.hexdigest()


def export_catalog(
    path: Path,
    session: requests.Session | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> ExportResult:
    """Build the catalog file at `path` from the live Wikidata data."""
    if session is None:
        with requests.Session() as own:
            return export_catalog(path, own, sleep)
    ids = list_items(session, sleep)
    logger.info("Wikidata lists %d songs", len(ids))
    return write_catalog(fetch_rows(session, ids, sleep), path)
