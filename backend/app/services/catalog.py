"""Song metadata catalog: an open list of songs with their listening links.

The catalog is an export of Wikidata (CC0) songs that have a Spotify track
or YouTube video ID. Maintainers publish each export as a release file, and
this module pins its URL, size and SHA-256. Every instance downloads the
pinned file on request and replaces its catalog with it; the file is never
part of the repository or the images.

The file is a gzip-compressed UTF-8 CSV whose header is exactly `COLUMNS`:

- ``wikidata_id``: the Wikidata item, for example ``Q123``; required, unique.
- ``title``: required. ``artist``: performers joined by ``"; "``.
- ``release_year``: a year from 1 to 2100.
- ``genres``: genre names joined by ``"|"``.
- ``spotify_track_id``, ``youtube_video_id``, ``isrc``,
  ``musicbrainz_recording_id``: identifiers in their usual formats.
- ``popularity``: the number of Wikipedia articles about the song.

Empty fields mean unknown. A file that breaks any of these rules is refused
as a whole, so a broken export never replaces a working catalog.
"""

from __future__ import annotations

import csv
import gzip
import io
import logging
import re
import unicodedata
import uuid
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import any_, delete, func, insert, select, text, true

from app.config import settings
from app.models.catalog import CatalogSong
from app.models.song import Song
from app.services.downloads import DownloadError, RemoteFile, download_cached
from app.services.listening_links import parse_listening_link
from app.services.youtube import youtube_watch_url

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    import requests
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Next to the uploaded audio, so a download survives a restart and resumes.
CACHE_DIR = Path(settings.upload_dir) / "catalog"
# The catalog may use at most 1 GB: the download, and the CSV inside it,
# which is about the size the rows take in the database.
MAX_DATASET_BYTES = 1024**3
MAX_UNPACKED_BYTES = 1024**3
INSERT_BATCH = 1000
# Any fixed number works; it only has to differ from other advisory locks.
IMPORT_LOCK_KEY = 345_001

COLUMNS = (
    "wikidata_id",
    "title",
    "artist",
    "release_year",
    "genres",
    "spotify_track_id",
    "youtube_video_id",
    "isrc",
    "musicbrainz_recording_id",
    "popularity",
)
MAX_TEXT = 500
MAX_GENRE = 100
MAX_GENRES = 20
MAX_POPULARITY = 2**31 - 1
WIKIDATA_ID = re.compile(r"Q[1-9][0-9]{0,14}")
SPOTIFY_TRACK_ID = re.compile(r"[0-9A-Za-z]{22}")
YOUTUBE_VIDEO_ID = re.compile(r"[0-9A-Za-z_-]{11}")
ISRC = re.compile(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}")


class CatalogError(Exception):
    """The catalog cannot be downloaded or imported; shown to the user."""


class CatalogDataset(BaseModel):
    """One published catalog export, pinned by its size and checksum."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Part of the cached file name, so a new release is downloaded again.
    version: str = Field(pattern=r"^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$")
    url: str = Field(max_length=2048)
    size_bytes: int = Field(gt=0, le=MAX_DATASET_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("url")
    @classmethod
    def _https_url(cls, value: str) -> str:
        if not value.startswith("https://") or any(char.isspace() for char in value):
            msg = "must be an https URL without spaces"
            raise ValueError(msg)
        return value


# The export this version of Songbook imports. A refresh is a new release
# pinned here. Releases are pre-releases, so they never show up as the
# latest app release.
PINNED_DATASET: CatalogDataset | None = CatalogDataset(
    version="2026-12-24",
    url=(
        "https://github.com/xbankov/songbook/releases/download/"
        "catalog-2026-12-24/catalog-2026-12-24.csv.gz"
    ),
    size_bytes=2_440_882,
    sha256="f3e305c92d9cb6d6a5cca9defad6b42213f5824510b75736a086e47f6d989c7e",
)


def pinned_dataset() -> CatalogDataset:
    if PINNED_DATASET is None:
        msg = (
            "This version of Songbook has no song catalog pinned yet, so "
            "there is nothing to import; a later release will add one."
        )
        raise CatalogError(msg)
    return PINNED_DATASET


def download_dataset(
    dataset: CatalogDataset,
    cache_dir: Path | None = None,
    session: requests.Session | None = None,
) -> Path:
    """The dataset's file, downloaded once into `cache_dir`."""
    target = (cache_dir or CACHE_DIR) / f"catalog-{dataset.version}.csv.gz"
    try:
        return download_cached(
            RemoteFile(
                url=dataset.url,
                label=f"song catalog {dataset.version}",
                max_bytes=dataset.size_bytes,
                sha256=dataset.sha256,
            ),
            target,
            session=session,
        )
    except DownloadError as e:
        raise CatalogError(str(e)) from e


def read_rows(path: Path) -> Iterator[dict[str, Any]]:
    """Every row of the catalog file, checked and converted for the table.

    Raises `CatalogError` naming the line of the first problem.
    """
    try:
        with gzip.open(path, "rb") as raw:
            lines = io.TextIOWrapper(raw, encoding="utf-8", newline="")
            reader = csv.reader(lines, strict=True)
            header = next(reader, None)
            if header is None or tuple(header) != COLUMNS:
                msg = (
                    "The catalog file does not start with the expected header "
                    f"({','.join(COLUMNS)})."
                )
                raise CatalogError(msg)
            for fields in reader:
                if raw.tell() > MAX_UNPACKED_BYTES:
                    msg = (
                        f"The catalog file unpacks to more than "
                        f"{MAX_UNPACKED_BYTES} bytes."
                    )
                    raise CatalogError(msg)
                try:
                    row = parse_row(fields)
                except ValueError as e:
                    msg = f"Line {reader.line_num} of the catalog file: {e}"
                    raise CatalogError(msg) from e
                yield row
    except csv.Error as e:
        msg = f"The catalog file is not valid CSV: {e}"
        raise CatalogError(msg) from e
    except UnicodeDecodeError as e:
        msg = f"The catalog file is not valid UTF-8: {e}"
        raise CatalogError(msg) from e
    except (OSError, EOFError, zlib.error) as e:
        msg = f"The catalog file is not a complete gzip file: {e}"
        raise CatalogError(msg) from e


def parse_row(fields: list[str]) -> dict[str, Any]:
    """One CSV row checked and converted for the table; ValueError if invalid."""
    if len(fields) != len(COLUMNS):
        msg = f"expected {len(COLUMNS)} fields, found {len(fields)}"
        raise ValueError(msg)
    if any("\x00" in value for value in fields):
        msg = "a field contains a NUL character"
        raise ValueError(msg)
    values = dict(zip(COLUMNS, map(str.strip, fields), strict=True))
    title = _text(values, "title")
    if title is None:
        msg = "title is empty"
        raise ValueError(msg)
    return {
        "wikidata_id": _identifier(values, "wikidata_id", WIKIDATA_ID, required=True),
        "title": title,
        "artist": _text(values, "artist"),
        "release_year": _number(values, "release_year", 1, 2100),
        "genres": _genres(values["genres"]),
        "spotify_track_id": _identifier(values, "spotify_track_id", SPOTIFY_TRACK_ID),
        "youtube_video_id": _identifier(values, "youtube_video_id", YOUTUBE_VIDEO_ID),
        "isrc": _isrc(values["isrc"]),
        "musicbrainz_recording_id": _uuid(values["musicbrainz_recording_id"]),
        "popularity": _number(values, "popularity", 0, MAX_POPULARITY),
    }


def _text(values: dict[str, str], column: str) -> str | None:
    value = values[column]
    if len(value) > MAX_TEXT:
        msg = f"{column} is longer than {MAX_TEXT} characters"
        raise ValueError(msg)
    return value or None


def _identifier(
    values: dict[str, str],
    column: str,
    pattern: re.Pattern[str],
    *,
    required: bool = False,
) -> str | None:
    value = values[column]
    if not value:
        if required:
            msg = f"{column} is empty"
            raise ValueError(msg)
        return None
    if not pattern.fullmatch(value):
        msg = f"{column} {value[:40]!r} is not valid"
        raise ValueError(msg)
    return value


def _number(
    values: dict[str, str], column: str, minimum: int, maximum: int
) -> int | None:
    value = values[column]
    if not value:
        return None
    if not value.isascii() or not value.isdigit():
        msg = f"{column} {value[:40]!r} is not a whole number"
        raise ValueError(msg)
    number = int(value)
    if not minimum <= number <= maximum:
        msg = f"{column} {number} is not between {minimum} and {maximum}"
        raise ValueError(msg)
    return number


def _genres(value: str) -> list[str]:
    genres = list(dict.fromkeys(g.strip() for g in value.split("|") if g.strip()))
    if len(genres) > MAX_GENRES:
        msg = f"more than {MAX_GENRES} genres"
        raise ValueError(msg)
    for genre in genres:
        if len(genre) > MAX_GENRE:
            msg = f"a genre is longer than {MAX_GENRE} characters"
            raise ValueError(msg)
    return genres


def _isrc(value: str) -> str | None:
    # ISRCs are often written with hyphens (CZ-ABC-26-00001).
    code = value.replace("-", "").upper()
    if not code:
        return None
    if not ISRC.fullmatch(code):
        msg = f"isrc {value[:40]!r} is not valid"
        raise ValueError(msg)
    return code


def _uuid(value: str) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        msg = f"musicbrainz_recording_id {value[:40]!r} is not valid"
        raise ValueError(msg) from None


def catalog_key(text: str) -> str:
    """Reduce a title or name to lower-case words without accents.

    Punctuation becomes a space, so "Don't Stop" and "Dont stop" differ but
    "Hey, Jude!" and "hey jude" agree. Letters of every script are kept: a
    Cyrillic or Japanese title must not shrink to an empty key. The key is
    cut to the column limits, so even a long title fits a B-tree index entry.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    # Composing again keeps scripts such as Hangul at their usual length.
    words = re.sub(r"[\W_]+", " ", unicodedata.normalize("NFC", bare).casefold())
    return " ".join(words.split())[:MAX_TEXT].rstrip()


def lookup_keys(title: str, artist: str | None) -> dict[str, Any]:
    """The `title_key` and `artist_keys` columns for a catalog song.

    The artist keys hold each performer and the whole list, so a lookup
    matches "Judy Collins" as well as "Judy Collins; Joan Baez".
    """
    names = [*(artist or "").split(";"), artist or ""]
    keys = dict.fromkeys(key for key in map(catalog_key, names) if key)
    return {"title_key": catalog_key(title), "artist_keys": list(keys)}


async def find_catalog_song(
    db: AsyncSession, title: str, artist: str | None = None
) -> CatalogSong | None:
    """The best catalog song for a title and, when given, its artist.

    With an artist, only songs by that performer count: a song of the same
    name by someone else would give the wrong recording. Among the matches,
    the best known one (highest popularity) wins.
    """
    title_key = catalog_key(title)
    if not title_key:
        return None
    query = select(CatalogSong).where(CatalogSong.title_key == title_key)
    if artist is not None and (artist_key := catalog_key(artist)):
        query = query.where(any_(CatalogSong.artist_keys) == artist_key)
    query = query.order_by(
        CatalogSong.popularity.desc().nulls_last(), CatalogSong.wikidata_id
    ).limit(1)
    return await db.scalar(query)


async def import_catalog(db: AsyncSession, path: Path) -> int:
    """Replace the whole catalog with the songs in `path`; returns the count.

    Runs in the caller's transaction: when the file turns out to be broken
    halfway, rolling back keeps the previous catalog. Readers keep seeing
    the previous rows until the transaction commits.
    """
    locked = await db.scalar(
        text("SELECT pg_try_advisory_xact_lock(:key)"),
        {"key": IMPORT_LOCK_KEY},
    )
    if not locked:
        msg = "Another catalog import is running; wait for it to finish."
        raise CatalogError(msg)
    await db.execute(delete(CatalogSong))
    seen: set[str] = set()
    batch: list[dict[str, Any]] = []
    # Reading the file blocks the event loop between batches; the import
    # runs only from the command line, where nothing else is waiting.
    for row in read_rows(path):
        if row["wikidata_id"] in seen:
            msg = f"The catalog file lists {row['wikidata_id']} more than once."
            raise CatalogError(msg)
        seen.add(row["wikidata_id"])
        batch.append(row | lookup_keys(row["title"], row["artist"]))
        if len(batch) == INSERT_BATCH:
            await db.execute(insert(CatalogSong), batch)
            batch = []
    if batch:
        await db.execute(insert(CatalogSong), batch)
    if not seen:
        msg = "The catalog file contains no songs."
        raise CatalogError(msg)
    logger.info("Imported %d catalog songs from %s", len(seen), path)
    return len(seen)


async def catalog_genres(db: AsyncSession, limit: int) -> list[tuple[str, int]]:
    """The genres with the most catalog songs, as (name, song count)."""
    genre = func.unnest(CatalogSong.genres).table_valued("genre").alias("genre")
    count = func.count().label("song_count")
    query = (
        select(genre.c.genre, count)
        .select_from(CatalogSong)
        .join(genre, true())
        .group_by(genre.c.genre)
        .order_by(count.desc(), genre.c.genre)
        .limit(limit)
    )
    rows = await db.execute(query)
    return [(name, song_count) for name, song_count in rows.all()]


async def top_catalog_songs(
    db: AsyncSession, genre: str | None, limit: int
) -> list[CatalogSong]:
    """The best known catalog songs, of one genre when it is given."""
    query = select(CatalogSong)
    if genre is not None:
        query = query.where(CatalogSong.genres.contains([genre]))
    query = query.order_by(
        CatalogSong.popularity.desc().nulls_last(), CatalogSong.wikidata_id
    ).limit(limit)
    return list(await db.scalars(query))


# The artist the song form fills in when it is left empty.
UNKNOWN_ARTIST = "Unknown"


def library_matches(
    catalog_songs: Iterable[CatalogSong],
    library: Iterable[tuple[uuid.UUID, str, str]],
) -> dict[str, uuid.UUID]:
    """The library song of each catalog song that is already in the library.

    `library` holds (id, title, artist) of the library's songs. A song
    matches when its title and artist reduce to the same keys as the catalog
    song's; a catalog song without an artist matches a library song whose
    artist is empty or "Unknown", as a song added from the catalog has.
    """
    by_title: dict[str, list[tuple[str, uuid.UUID]]] = {}
    for song_id, title, artist in library:
        by_title.setdefault(catalog_key(title), []).append(
            (catalog_key(artist or ""), song_id)
        )
    unknown = {"", catalog_key(UNKNOWN_ARTIST)}
    matches: dict[str, uuid.UUID] = {}
    for song in catalog_songs:
        artist_keys = set(lookup_keys(song.title, song.artist)["artist_keys"])
        for artist_key, song_id in by_title.get(catalog_key(song.title), []):
            if artist_key in artist_keys or (not artist_keys and artist_key in unknown):
                matches[song.wikidata_id] = song_id
                break
    return matches


async def find_library_matches(
    db: AsyncSession, catalog_songs: list[CatalogSong]
) -> dict[str, uuid.UUID]:
    """`library_matches` against the songs in the library now."""
    if not catalog_songs:
        return {}
    # The keys are computed in Python, so every title is read; a personal
    # library is small enough for that to stay fast.
    rows = await db.execute(
        select(Song.id, Song.title, Song.artist).where(Song.deleted_at.is_(None))
    )
    return library_matches(catalog_songs, rows.tuples().all())


def song_from_catalog(song: CatalogSong) -> Song:
    """A library song with the catalog song's title, artist and links.

    The body stays empty: chords are added later by the user, never fetched
    on their behalf.
    """
    metadata: dict[str, Any] = {}
    if song.spotify_track_id:
        metadata["listening_links"] = [
            parse_listening_link(f"spotify:track:{song.spotify_track_id}")
        ]
    if song.youtube_video_id:
        metadata["youtube_url"] = youtube_watch_url(song.youtube_video_id)
    return Song(
        title=song.title,
        artist=song.artist or UNKNOWN_ARTIST,
        capo=0,
        body="",
        metadata_=metadata,
        tags=[],
    )
