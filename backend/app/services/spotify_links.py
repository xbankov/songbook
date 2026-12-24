"""Finding a song's Spotify track in the local song metadata catalog.

A lookup attaches a track only when it is sure of it; otherwise it offers a
few tracks to choose from. An attached link records how it was found, and a
Spotify link the song already has is never replaced.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.models.settings import Settings
from app.services.catalog_links import CatalogLookup, Confidence, find_catalog_links
from app.services.listening_links import (
    MAX_LINKS,
    InvalidListeningLinkError,
    parse_listening_link,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.catalog import CatalogSong
    from app.models.song import Song

logger = logging.getLogger(__name__)


class SpotifyLinkExistsError(Exception):
    """The song has a Spotify link already; a lookup must not replace it."""


async def find_spotify_tracks(
    db: AsyncSession, title: str, artist: str | None
) -> CatalogLookup:
    """Look up the Spotify track of a song by its title and artist."""
    return await find_catalog_links(db, title, artist, "spotify_track_id")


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
