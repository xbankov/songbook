"""Finding a song's YouTube video in the local song metadata catalog.

A lookup attaches a video only when it is sure of it; otherwise it offers a
few videos to choose from. An attached video records how it was found, and a
YouTube link the song already has is never replaced.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from app.services.catalog_links import CatalogLookup, Confidence, find_catalog_links
from app.services.youtube import VIDEO_ID, youtube_video_id, youtube_watch_url

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.catalog import CatalogSong
    from app.models.song import Song

# Where the song keeps how its YouTube link was found, next to `youtube_url`.
FOUND_KEY = "youtube_found"
LINK_EXISTS = "This song has a YouTube link already. Remove it to look up another."


class YoutubeLinkExistsError(Exception):
    """The song has a YouTube link already; a lookup must not replace it."""


async def find_youtube_videos(
    db: AsyncSession, title: str, artist: str | None
) -> CatalogLookup:
    """Look up the YouTube video of a song by its title and artist."""
    return await find_catalog_links(db, title, artist, "youtube_video_id")


def youtube_search_url(title: str, artist: str | None) -> str:
    """A YouTube search page for the song, for when no video is known.

    The browser opens it only when the user clicks it, so an instance
    without a catalog still offers a way to find the video.
    """
    query = " ".join(part.strip() for part in (artist or "", title) if part.strip())
    return f"https://www.youtube.com/results?{urlencode({'search_query': query})}"


def has_youtube_link(metadata: dict[str, Any] | None) -> bool:
    return bool((metadata or {}).get("youtube_url"))


def attach_youtube_video(
    song: Song, video: CatalogSong, confidence: Confidence
) -> None:
    """Set the catalog video as the song's YouTube link, with how it was found.

    Raises YoutubeLinkExistsError when the song has a YouTube link.
    """
    video_id = video.youtube_video_id
    if not video_id or not VIDEO_ID.fullmatch(video_id):
        msg = f"Catalog song {video.wikidata_id} has no YouTube video."
        raise ValueError(msg)
    metadata = dict(song.metadata_ or {})
    if has_youtube_link(metadata):
        raise YoutubeLinkExistsError(LINK_EXISTS)
    metadata["youtube_url"] = youtube_watch_url(video_id)
    metadata[FOUND_KEY] = {
        "source": "catalog",
        "confidence": confidence,
        "found_on": datetime.now(UTC).date().isoformat(),
        "video_id": video_id,
        "wikidata_id": video.wikidata_id,
        "title": video.title,
        "artist": video.artist,
    }
    song.metadata_ = metadata


def set_manual_youtube_url(metadata: dict[str, Any], url: str | None) -> None:
    """Store a YouTube link the user typed, or clear it when `url` is None.

    How a link was found describes only that video, so the record is kept
    while the link stays the same and dropped as soon as the user changes it.
    """
    found = metadata.get(FOUND_KEY)
    same_video = (
        url is not None
        and isinstance(found, dict)
        and found.get("video_id") == youtube_video_id(url)
    )
    if url is None:
        metadata.pop("youtube_url", None)
    else:
        metadata["youtube_url"] = url
    if not same_video:
        metadata.pop(FOUND_KEY, None)
