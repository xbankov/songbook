"""Finding a song's Spotify track in the local song metadata catalog.

A lookup attaches a track only when it is sure of it; otherwise it offers a
few tracks to choose from. An attached link records how it was found, and a
Spotify link the song already has is never replaced.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import any_, select
from sqlalchemy.exc import SQLAlchemyError

from app.models.catalog import CatalogSong
from app.models.settings import Settings
from app.services.catalog import UNKNOWN_ARTIST, catalog_key
from app.services.listening_links import (
    MAX_LINKS,
    InvalidListeningLinkError,
    parse_listening_link,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.song import Song

logger = logging.getLogger(__name__)

MAX_CANDIDATES = 3
# Catalog rows read per query. A song can be listed more than once (a
# re-release, a duplicate item), so more rows than candidates are read to
# see every track a title and artist lead to.
MAX_ROWS = 20

# "high": the title and artist led to exactly one track, so it was attached
# without asking. "chosen": the user picked it from the offered tracks.
Confidence = Literal["high", "chosen"]


class SpotifyLinkExistsError(Exception):
    """The song has a Spotify link already; a lookup must not replace it."""


@dataclass(frozen=True)
class SpotifyLookup:
    """The track to attach when the lookup is sure, else tracks to choose from."""

    match: CatalogSong | None = None
    candidates: list[CatalogSong] = field(default_factory=list)


def _artist_key(artist: str | None) -> str:
    # The song form fills in "Unknown" for an empty artist; it names nobody.
    key = catalog_key(artist or "")
    return "" if key == catalog_key(UNKNOWN_ARTIST) else key


def _distinct_tracks(songs: list[CatalogSong]) -> list[CatalogSong]:
    tracks: dict[str, CatalogSong] = {}
    for song in songs:
        if song.spotify_track_id:
            tracks.setdefault(song.spotify_track_id, song)
    return list(tracks.values())


async def find_spotify_tracks(
    db: AsyncSession, title: str, artist: str | None
) -> SpotifyLookup:
    """Look up the Spotify track of a song by its title and artist.

    The match is certain only when the title and artist lead to a single
    track. A song with the same title by someone else, or a song without an
    artist, is only offered: attaching it could give the wrong recording.
    """
    title_key = catalog_key(title)
    if not title_key:
        return SpotifyLookup()
    query = (
        select(CatalogSong)
        .where(
            CatalogSong.title_key == title_key,
            CatalogSong.spotify_track_id.is_not(None),
        )
        .order_by(CatalogSong.popularity.desc().nulls_last(), CatalogSong.wikidata_id)
        .limit(MAX_ROWS)
    )
    by_artist: list[CatalogSong] = []
    if artist_key := _artist_key(artist):
        by_artist = _distinct_tracks(
            list(
                await db.scalars(
                    query.where(any_(CatalogSong.artist_keys) == artist_key)
                )
            )
        )
        if len(by_artist) == 1:
            return SpotifyLookup(match=by_artist[0])
    by_title = list(await db.scalars(query))
    candidates = _distinct_tracks([*by_artist, *by_title])[:MAX_CANDIDATES]
    return SpotifyLookup(candidates=candidates)


def has_spotify_link(metadata: dict[str, Any] | None) -> bool:
    links = (metadata or {}).get("listening_links")
    if not isinstance(links, list):
        return False
    return any(
        isinstance(link, dict) and link.get("service") == "spotify" for link in links
    )


def attach_spotify_link(song: Song, track: CatalogSong, confidence: Confidence) -> None:
    """Add the catalog track as the song's Spotify link, with how it was found.

    Raises SpotifyLinkExistsError when the song has a Spotify link, and
    InvalidListeningLinkError when the song has no room for another link.
    """
    if not track.spotify_track_id:
        msg = f"Catalog song {track.wikidata_id} has no Spotify track."
        raise ValueError(msg)
    metadata = dict(song.metadata_ or {})
    if has_spotify_link(metadata):
        msg = "This song has a Spotify link already. Remove it to look up another."
        raise SpotifyLinkExistsError(msg)
    stored = metadata.get("listening_links")
    links = list(stored) if isinstance(stored, list) else []
    if len(links) >= MAX_LINKS:
        msg = f"A song can have at most {MAX_LINKS} listening links."
        raise InvalidListeningLinkError(msg)
    link: dict[str, Any] = parse_listening_link(
        f"spotify:track:{track.spotify_track_id}"
    )
    link["found"] = {
        "source": "catalog",
        "confidence": confidence,
        "found_on": datetime.now(UTC).date().isoformat(),
        "wikidata_id": track.wikidata_id,
        "title": track.title,
        "artist": track.artist,
    }
    metadata["listening_links"] = [*links, link]
    song.metadata_ = metadata


async def find_links_enabled(db: AsyncSession) -> bool:
    """Whether new songs get a Spotify link from the catalog without a click.

    A failed read counts as off and is logged: the caller is saving songs,
    and a missing link must not fail that.
    """
    try:
        # The savepoint keeps the caller's transaction usable if this fails.
        async with db.begin_nested():
            enabled = await db.scalar(select(Settings.find_spotify_links).limit(1))
    except SQLAlchemyError:
        logger.exception("Could not read the Spotify lookup setting")
        return False
    # No settings row yet means the defaults, and the lookup is on by default.
    return enabled is not False


async def find_links_for_new_songs(db: AsyncSession, songs: Sequence[Song]) -> None:
    """Attach the Spotify track of each new song the catalog is sure of.

    Unsure results are not attached or kept; the song page offers them when
    the user looks the link up. A failed lookup is logged and the songs are
    saved without a link, because a lookup must never fail a create or an
    import. Songs that have a Spotify link already are left alone.
    """
    pending = [song for song in songs if not has_spotify_link(song.metadata_)]
    if not pending:
        return
    # Opening a savepoint flushes the caller's pending writes first. Flushing
    # here, outside the catches below, lets a failed insert of the song itself
    # fail the request with its own error instead of passing as a lookup error.
    await db.flush()
    if not await find_links_enabled(db):
        return
    try:
        async with db.begin_nested():
            lookups = [
                (song, await find_spotify_tracks(db, song.title, song.artist))
                for song in pending
            ]
    except SQLAlchemyError:
        logger.exception(
            "Spotify lookup failed; %d new songs were saved without a link",
            len(pending),
        )
        return
    for song, lookup in lookups:
        if lookup.match is None:
            continue
        try:
            attach_spotify_link(song, lookup.match, "high")
        except InvalidListeningLinkError:
            # The song came with as many links as it may have.
            logger.info("Song %s has no room for a Spotify link", song.id)
