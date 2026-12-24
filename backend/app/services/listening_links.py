"""Listening links for songs: Spotify, Apple Music, YouTube Music or any page.

The links come from users and are shown as clickable links and, for Spotify,
an embedded player, so every URL is checked and stored in a canonical form.
"""

import re
from typing import Any
from urllib.parse import urlparse

MAX_LINKS = 10
SPOTIFY_TRACK_ID = re.compile(r"[A-Za-z0-9]{22}")
SPOTIFY_URI = re.compile(r"spotify:track:([A-Za-z0-9]{22})")
# Spotify adds a locale segment such as /intl-de/ to shared links.
SPOTIFY_TRACK_PATH = re.compile(r"/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?track/([^/]+)/?")
SERVICE_HOSTS = {
    "music.apple.com": "apple_music",
    "music.youtube.com": "youtube_music",
}


class InvalidListeningLinkError(ValueError):
    """The text is not a link the song page can show safely."""


def _spotify_track_id(text: str, path: str) -> str:
    match = SPOTIFY_TRACK_PATH.fullmatch(path)
    if match and SPOTIFY_TRACK_ID.fullmatch(match.group(1)):
        return match.group(1)
    msg = f"Not a Spotify track link: {text}"
    raise InvalidListeningLinkError(msg)


def parse_listening_link(text: str) -> dict[str, str]:
    """Return ``{"service", "url"}`` for a link, or raise InvalidListeningLinkError."""
    text = text.strip()
    uri = SPOTIFY_URI.fullmatch(text)
    if uri:
        return {
            "service": "spotify",
            "url": f"https://open.spotify.com/track/{uri.group(1)}",
        }
    if not text or any(ch.isspace() or not ch.isprintable() for ch in text):
        msg = f"Not a web link: {text!r}"
        raise InvalidListeningLinkError(msg)
    url = text if "://" in text else f"https://{text}"
    try:
        parsed = urlparse(url)
        _ = parsed.port  # Raises ValueError for a port that is not a number.
    except ValueError as exc:
        msg = f"Not a web link: {text}"
        raise InvalidListeningLinkError(msg) from exc
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() not in ("http", "https") or "." not in host:
        msg = f"Not a web link: {text}"
        raise InvalidListeningLinkError(msg)
    if parsed.username is not None or parsed.password is not None:
        msg = f"Links with a user name or password are not allowed: {text}"
        raise InvalidListeningLinkError(msg)
    # The song page strips "www." too, so both sides agree on the service.
    host = host.removeprefix("www.")
    if host == "open.spotify.com":
        track_id = _spotify_track_id(text, parsed.path)
        return {
            "service": "spotify",
            "url": f"https://open.spotify.com/track/{track_id}",
        }
    service = SERVICE_HOSTS.get(host, "link")
    if service != "link":
        # Streaming services only serve https; never store a plain http link.
        url = parsed._replace(scheme="https").geturl()
    return {"service": service, "url": url}


def parse_listening_links(texts: list[str]) -> list[dict[str, str]]:
    """Parse a song's links in order, dropping blanks and duplicates."""
    links: list[dict[str, str]] = []
    for text in texts:
        if not text.strip():
            continue
        link = parse_listening_link(text)
        if link not in links:
            links.append(link)
    if len(links) > MAX_LINKS:
        msg = f"A song can have at most {MAX_LINKS} listening links."
        raise InvalidListeningLinkError(msg)
    return links


def keep_found_details(
    links: list[dict[str, Any]], previous: object
) -> list[dict[str, Any]]:
    """Copy how each unchanged link was found from the previous list.

    A link that a lookup found keeps that record while the user edits the
    other links; a link the user changed is their own and gets none.
    """
    found: dict[tuple[object, object], object] = {}
    if isinstance(previous, list):
        for link in previous:
            if isinstance(link, dict) and isinstance(link.get("found"), dict):
                found.setdefault((link.get("service"), link.get("url")), link["found"])
    kept: list[dict[str, Any]] = []
    for link in links:
        details = found.get((link["service"], link["url"]))
        kept.append(link if details is None else {**link, "found": details})
    return kept
