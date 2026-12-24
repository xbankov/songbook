"""Read a list of song references into rows: the first step of a list import.

A reference names a song (artist and title, maybe an album or ISRC) or points
at a page with its chords (a URL). The list comes as pasted lines, a CSV/TSV
export (Exportify works), a URL list or a browser bookmarks export.

Nothing here reads or writes the database: the caller passes in what the
library and the song catalog hold. A line that cannot be read becomes a row
with an error, so one bad line never hides the rest of the list. The input
is hostile: its size and row count are limited and every URL is checked.
"""

from __future__ import annotations

import csv
import re
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from app.services.catalog import UNKNOWN_ARTIST, catalog_key

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Sequence

    from app.models.catalog import CatalogSong

MAX_INPUT_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000
MAX_FIELD_CHARS = 512
MAX_URL_CHARS = 2048
MAX_KEY_CHARS = 16
# Python refuses to parse integers of thousands of digits, and no real song
# length needs more than a few, so longer duration cells are rejected first.
MAX_DURATION_CHARS = 16
# Seconds in a minute, and minutes in an hour.
CLOCK_BASE = 60

LINES = "lines"
TABLE = "table"
BOOKMARKS = "bookmarks"

# Row status after dedupe and catalog matching.
MATCHED = "matched"  # found in the song catalog
NEEDS_SOURCE = "needs_source"  # not in the catalog and without a URL
LINKED = "linked"  # carries its own URL, so it is not matched
DUPLICATE = "duplicate"
INVALID = "invalid"

# Column names as they appear in hand-made sheets and in Exportify exports,
# compared after case folding and trimming.
_COLUMNS = {
    "title": ("title", "track name", "track", "song", "name"),
    "artist": ("artist", "artists", "artist name", "artist name(s)"),
    "album": ("album", "album name"),
    "isrc": ("isrc",),
    "url": ("url", "link"),
    "key": ("key",),
    "duration": ("duration", "length"),
    "duration_ms": ("duration (ms)", "track duration (ms)"),
}
# "Artist - Title", also with the en or em dash that copied text often has.
_ARTIST_TITLE = re.compile(r"\s+[-\u2013\u2014]\s+")
# re.ASCII keeps \d to 0-9: other Unicode digits would pass the check but
# never match a real ISRC or make a sensible duration.
_DURATION = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})$", re.ASCII)
_ISRC = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$", re.ASCII)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# The scheme and host of a URL, the parts where case never matters.
_URL_ORIGIN = re.compile(r"^[a-z][a-z0-9+.-]*://[^/?#]*", re.IGNORECASE)
# A URL key is a string and a song key a (title, artist) pair, so the two
# kinds never match each other.
_Key = str | tuple[str, str]


class ReferenceListError(Exception):
    """The whole list cannot be read; the message is shown to the user."""


@dataclass
class ReferenceRow:
    """One song reference, or why its line could not be read.

    ``line`` is the 1-based line in the input (for a table, the data row
    after the header), so the user can find the line to fix.
    """

    index: int
    line: int
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    isrc: str | None = None
    url: str | None = None
    key: str | None = None
    duration_seconds: int | None = None
    label: str | None = None
    error: str | None = None
    duplicate: bool = False
    # Set on a duplicate: the library song it repeats, or else the index of
    # the earlier row in the same list.
    library_song_id: uuid.UUID | None = None
    duplicate_of: int | None = None
    status: str = ""
    # Set on a matched row: the catalog song, as the preview shows it.
    catalog: dict[str, Any] | None = None

    def preview(self) -> dict:
        return asdict(self)


@dataclass
class ReferenceList:
    format: str
    rows: list[ReferenceRow]


def parse_reference_list(text: str, filename: str | None = None) -> ReferenceList:
    """Rows of the list, in input order; the format is taken from the input.

    Raises ReferenceListError when the input is empty, too large or has too
    many rows, or when a CSV/TSV file has no title or URL column.
    """
    if len(text.encode("utf-8")) > MAX_INPUT_BYTES:
        msg = f"The list is too large (max {MAX_INPUT_BYTES // (1024 * 1024)} MB)."
        raise ReferenceListError(msg)
    if not text.strip():
        msg = "The list is empty."
        raise ReferenceListError(msg)

    suffix = PurePosixPath(filename).suffix.lower() if filename else ""
    if _is_bookmarks(text, suffix):
        result = ReferenceList(BOOKMARKS, _bookmark_rows(text))
    else:
        table = _table_rows(text, suffix)
        if table is not None:
            result = ReferenceList(TABLE, table)
        else:
            result = ReferenceList(LINES, _line_rows(text))

    if not result.rows:
        msg = "No song references found in the list."
        raise ReferenceListError(msg)
    if len(result.rows) > MAX_ROWS:
        msg = f"The list has too many rows (max {MAX_ROWS})."
        raise ReferenceListError(msg)
    return result


def mark_duplicate_references(
    rows: Sequence[ReferenceRow],
    songs: Iterable[tuple[uuid.UUID, str, str]],
    sources: Iterable[tuple[uuid.UUID, str]],
) -> None:
    """Flag rows whose song is already in the library or earlier in the list.

    ``songs`` holds (id, title, artist) and ``sources`` (song id, URL) of the
    library, oldest first, so the oldest song wins when the library holds a
    song twice. A row is a duplicate when its URL or its title and artist
    were seen before; rows with an error are left alone.
    """
    library: dict[_Key, uuid.UUID] = {}
    for song_id, url in sources:
        library.setdefault(_url_key(url), song_id)
    for song_id, title, artist in songs:
        if key := _song_key(title, artist):
            library.setdefault(key, song_id)

    earlier: dict[_Key, int] = {}
    for row in rows:
        if row.error:
            continue
        keys = _row_keys(row)
        song_id = next((library[key] for key in keys if key in library), None)
        first = next((earlier[key] for key in keys if key in earlier), None)
        if song_id is not None:
            row.duplicate, row.library_song_id = True, song_id
        elif first is not None:
            row.duplicate, row.duplicate_of = True, first
        for key in keys:
            earlier.setdefault(key, row.index)


def catalog_title_keys(rows: Iterable[ReferenceRow]) -> set[str]:
    """Title keys of the rows that `match_catalog_references` looks up."""
    keys = {
        catalog_key(row.title or "")
        for row in rows
        if not (row.error or row.duplicate or row.url)
    }
    return keys - {""}


def match_catalog_references(
    rows: Sequence[ReferenceRow], catalog_songs: Iterable[CatalogSong]
) -> None:
    """Match rows to the song catalog and give every row its status.

    Run after `mark_duplicate_references`. ``catalog_songs`` holds the
    catalog songs with the rows' title keys, best known first. With an
    artist, only songs by that performer count, so a song of the same name
    by someone else is never taken for it. Without an artist, the title must
    lead to a single catalog song. Rows with an error, a duplicate or a URL
    are not matched.
    """
    by_title: dict[str, list[CatalogSong]] = {}
    for song in catalog_songs:
        by_title.setdefault(song.title_key, []).append(song)
    for row in rows:
        if row.error:
            row.status = INVALID
        elif row.duplicate:
            row.status = DUPLICATE
        elif row.url:
            row.status = LINKED
        elif song := _best_match(row, by_title):
            row.status, row.catalog = MATCHED, _catalog_preview(song)
        else:
            row.status = NEEDS_SOURCE


def _best_match(
    row: ReferenceRow, by_title: dict[str, list[CatalogSong]]
) -> CatalogSong | None:
    title_key = catalog_key(row.title or "")
    if not title_key:
        return None
    candidates = by_title.get(title_key, [])
    artist_key = catalog_key(row.artist or "")
    if artist_key in ("", catalog_key(UNKNOWN_ARTIST)):
        return candidates[0] if len(candidates) == 1 else None
    return next((song for song in candidates if artist_key in song.artist_keys), None)


def _catalog_preview(song: CatalogSong) -> dict[str, Any]:
    return {
        "wikidata_id": song.wikidata_id,
        "title": song.title,
        "artist": song.artist,
        "release_year": song.release_year,
        "spotify_track_id": song.spotify_track_id,
        "youtube_video_id": song.youtube_video_id,
    }


def _row_keys(row: ReferenceRow) -> list[_Key]:
    keys: list[_Key] = []
    if row.url:
        keys.append(_url_key(row.url))
    if song := _song_key(row.title, row.artist):
        keys.append(song)
    return keys


def _song_key(title: str | None, artist: str | None) -> tuple[str, str] | None:
    """Title and artist compared without case, accents or punctuation.

    The library stores a missing artist as "Unknown", so a row without an
    artist is compared the same way. A title without letters or digits has
    no key, because it would match every other such title.
    """
    title_key = catalog_key(title or "")
    if not title_key:
        return None
    return title_key, catalog_key(artist or "Unknown")


def _url_key(url: str) -> str:
    return _URL_ORIGIN.sub(lambda match: match.group().lower(), url, count=1)


def _is_bookmarks(text: str, suffix: str) -> bool:
    if suffix in (".html", ".htm"):
        return True
    start = text.lstrip()[:64].casefold()
    return start.startswith(("<!doctype", "<html", "<dl"))


def _line_rows(text: str) -> list[ReferenceRow]:
    rows: list[ReferenceRow] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if len(rows) > MAX_ROWS:
            break
        row = ReferenceRow(index=len(rows), line=number)
        rows.append(row)
        if _looks_like_url(line):
            _set_url(row, line)
            continue
        match _ARTIST_TITLE.split(line, maxsplit=1):
            case [artist, title] if artist.strip() and title.strip():
                _set_text(row, "artist", artist)
                _set_text(row, "title", title)
            case _:
                row.error = "Expected 'Artist - Title' or a URL."
    return rows


def _table_rows(text: str, suffix: str) -> list[ReferenceRow] | None:
    """Rows of a CSV/TSV table, or None when the input is not a table.

    Without a .csv or .tsv name the input counts as a table only when its
    first line is a header naming a title or URL column, so a pasted line
    with a comma stays a line.
    """
    lines = text.splitlines()
    header_at = next((i for i, line in enumerate(lines) if line.strip()), 0)
    header_line = lines[header_at]
    delimiter = _delimiter(header_line, suffix)
    try:
        reader = csv.reader(lines[header_at:], delimiter=delimiter)
        header = next(reader)
        columns = _columns(header)
        if "title" not in columns and "url" not in columns:
            if suffix in (".csv", ".tsv"):
                msg = "The table needs a 'title' or 'url' column in its first line."
                raise ReferenceListError(msg)
            return None
        rows: list[ReferenceRow] = []
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue
            if len(rows) > MAX_ROWS:
                break
            rows.append(_table_row(len(rows), reader.line_num - 1, cells, columns))
    except csv.Error as e:
        msg = f"Could not read the table: {e}."
        raise ReferenceListError(msg) from e
    return rows


def _delimiter(header: str, suffix: str) -> str:
    if suffix == ".tsv" or "\t" in header:
        return "\t"
    if ";" in header and "," not in header:
        return ";"
    return ","


def _columns(header: list[str]) -> dict[str, int]:
    """Field name to column position; the first matching column wins."""
    columns: dict[str, int] = {}
    for position, heading in enumerate(header):
        name = heading.strip().lstrip("\ufeff").casefold()
        for field, aliases in _COLUMNS.items():
            if name in aliases and field not in columns:
                columns[field] = position
    return columns


def _table_row(
    index: int, line: int, cells: list[str], columns: dict[str, int]
) -> ReferenceRow:
    def cell(field: str) -> str:
        position = columns.get(field)
        if position is None or position >= len(cells):
            return ""
        return cells[position].strip()

    row = ReferenceRow(index=index, line=line)
    for field in ("title", "artist", "album"):
        _set_text(row, field, cell(field))
    _set_isrc(row, cell("isrc"))
    _set_key(row, cell("key"))
    _set_duration(row, cell("duration"), cell("duration_ms"))
    if url := cell("url"):
        _set_url(row, url)
    elif not row.title:
        _fail(row, "The row has neither a title nor a URL.")
    return row


class _BookmarkLinks(HTMLParser):
    """The address and text of every link; folders and the rest are ignored."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[int, str, list[str]]] = []
        self._open: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        href = next((value or "" for name, value in attrs if name == "href"), "")
        self._open = []
        self.links.append((self.getpos()[0], href, self._open))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._open = None

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            self._open.append(data)


def _bookmark_rows(text: str) -> list[ReferenceRow]:
    parser = _BookmarkLinks()
    parser.feed(text)
    parser.close()
    rows: list[ReferenceRow] = []
    for line, href, parts in parser.links:
        if len(rows) > MAX_ROWS:
            break
        row = ReferenceRow(index=len(rows), line=line)
        rows.append(row)
        _set_text(row, "label", "".join(parts))
        _set_url(row, href.strip())
    return rows


def _looks_like_url(value: str) -> bool:
    return "://" in value.split(maxsplit=1)[0]


def _set_url(row: ReferenceRow, value: str) -> None:
    """Keep the URL only when it is a plain web address."""
    if len(value) > MAX_URL_CHARS:
        _fail(row, f"The URL is too long (max {MAX_URL_CHARS} characters).")
        return
    if not value or any(char.isspace() for char in value) or _CONTROL.search(value):
        _fail(row, "Not a valid URL.")
        return
    try:
        parts = urlsplit(value)
        # Reading the port raises ValueError when it is not a number in range.
        port_ok = parts.port != 0
    except ValueError:
        port_ok = False
    if not port_ok:
        _fail(row, "Not a valid URL.")
        return
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        _fail(row, "Only http and https links can be imported.")
        return
    row.url = value


def _set_text(row: ReferenceRow, field: str, value: str) -> None:
    value = " ".join(_CONTROL.sub(" ", value).split())
    setattr(row, field, value[:MAX_FIELD_CHARS] or None)


def _set_isrc(row: ReferenceRow, value: str) -> None:
    if not value:
        return
    isrc = value.replace("-", "").upper()
    if _ISRC.match(isrc):
        row.isrc = isrc
    else:
        _fail(row, f"Not a valid ISRC: {value[:32]}.")


def _set_key(row: ReferenceRow, value: str) -> None:
    if not value:
        return
    if len(value) > MAX_KEY_CHARS:
        _fail(row, f"The key is too long (max {MAX_KEY_CHARS} characters).")
        return
    row.key = value


def _set_duration(row: ReferenceRow, value: str, milliseconds: str) -> None:
    if len(value) > MAX_DURATION_CHARS or len(milliseconds) > MAX_DURATION_CHARS:
        seconds = None
    elif value:
        seconds = _seconds(value)
    elif _is_ascii_number(milliseconds):
        seconds = round(int(milliseconds) / 1000)
    elif milliseconds:
        seconds = None
    else:
        return
    if seconds is None:
        _fail(row, "The duration must be seconds, m:ss or h:mm:ss.")
    else:
        row.duration_seconds = seconds


def _seconds(value: str) -> int | None:
    """Seconds in "258", "4:18" or "1:04:18"; None when it is none of those."""
    if _is_ascii_number(value):
        return int(value)
    match = _DURATION.match(value)
    if not match:
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    if seconds >= CLOCK_BASE or (hours and minutes >= CLOCK_BASE):
        return None
    return (hours * CLOCK_BASE + minutes) * CLOCK_BASE + seconds


def _is_ascii_number(value: str) -> bool:
    # str.isdecimal() also accepts digits of other scripts, which int() reads.
    return value.isascii() and value.isdecimal()


def _fail(row: ReferenceRow, message: str) -> None:
    """Record why the row cannot be used; the first problem found is kept."""
    row.error = row.error or message
