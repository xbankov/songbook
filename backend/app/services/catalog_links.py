"""Finding a library song in the local song metadata catalog by title and artist.

Spotify and YouTube links are looked up the same way: a link is attached
without asking only when the title and artist lead to exactly one recording,
and otherwise a few recordings are offered to choose from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from sqlalchemy import any_, select

from app.models.catalog import CatalogSong
from app.services.catalog import UNKNOWN_ARTIST, catalog_key

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

MAX_CANDIDATES = 3
# Catalog rows read per query. A song can be listed more than once (a
# re-release, a duplicate item), so more rows than candidates are read to
# see every recording a title and artist lead to.
MAX_ROWS = 20

# "high": the title and artist led to exactly one recording, so it was
# attached without asking. "chosen": the user picked it from the offered ones.
Confidence = Literal["high", "chosen"]

# The catalog column that holds the link a lookup is looking for.
LinkColumn = Literal["spotify_track_id", "youtube_video_id"]


@dataclass(frozen=True)
class CatalogLookup:
    """The catalog song to attach when the lookup is sure, else ones to choose from."""

    match: CatalogSong | None = None
    candidates: list[CatalogSong] = field(default_factory=list)


def _artist_key(artist: str | None) -> str:
    # The song form fills in "Unknown" for an empty artist; it names nobody.
    key = catalog_key(artist or "")
    return "" if key == catalog_key(UNKNOWN_ARTIST) else key


def _distinct(songs: list[CatalogSong], column: LinkColumn) -> list[CatalogSong]:
    by_link: dict[str, CatalogSong] = {}
    for song in songs:
        if link := getattr(song, column):
            by_link.setdefault(link, song)
    return list(by_link.values())


async def find_catalog_links(
    db: AsyncSession, title: str, artist: str | None, column: LinkColumn
) -> CatalogLookup:
    """Look up the catalog songs with a link in `column` for a title and artist.

    The match is certain only when the title and artist lead to a single
    link. A song with the same title by someone else, or a song without an
    artist, is only offered: attaching it could give the wrong recording.
    """
    title_key = catalog_key(title)
    if not title_key:
        return CatalogLookup()
    link = getattr(CatalogSong, column)
    query = (
        select(CatalogSong)
        .where(CatalogSong.title_key == title_key, link.is_not(None))
        .order_by(CatalogSong.popularity.desc().nulls_last(), CatalogSong.wikidata_id)
        .limit(MAX_ROWS)
    )
    by_artist: list[CatalogSong] = []
    if artist_key := _artist_key(artist):
        by_artist = _distinct(
            list(
                await db.scalars(
                    query.where(any_(CatalogSong.artist_keys) == artist_key)
                )
            ),
            column,
        )
        if len(by_artist) == 1:
            return CatalogLookup(match=by_artist[0])
    by_title = list(await db.scalars(query))
    candidates = _distinct([*by_artist, *by_title], column)[:MAX_CANDIDATES]
    return CatalogLookup(candidates=candidates)
