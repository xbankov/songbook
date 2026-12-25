"""Download a large file once, resuming after a failure, and keep it cached.

Song packs and the song catalog both fetch big files from a pinned URL. A
flaky connection must not mean starting over, a broken or hostile reply must
never be cached, and two commands must not write the same file at once.
"""

from __future__ import annotations

import fcntl
import hashlib
import logging
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING

import requests

from app.config import settings

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

logger = logging.getLogger(__name__)

# Seconds to connect, and to wait for each chunk of the download.
DOWNLOAD_TIMEOUT = (10, 60)
CHUNK_BYTES = 256 * 1024
USER_AGENT = (
    f"Songbook/{settings.app_version} (self-hosted open data import; "
    "+https://github.com/xbankov/songbook)"
)


class DownloadError(Exception):
    """The file cannot be downloaded or is not what was expected."""


@dataclass(frozen=True)
class RemoteFile:
    """A file to download, with what is known about it beforehand."""

    url: str
    label: str  # names the file in messages, for example "song pack folk"
    max_bytes: int
    sha256: str | None = None


def download_cached(
    remote: RemoteFile,
    target: Path,
    *,
    check: Callable[[Path], None] | None = None,
    session: requests.Session | None = None,
) -> Path:
    """The remote file, downloaded once to `target`.

    An interrupted download leaves a ``.part`` file that the next call
    resumes with an HTTP range request. The file is cached only after it
    fits `max_bytes`, matches `sha256` (when given) and passes `check`, which
    raises `DownloadError` to refuse it.
    """
    label = remote.label
    if target.is_file():
        logger.info("Using the cached %s at %s", label, target)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_suffix(".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            msg = (
                f"The {label} is already being downloaded; "
                "wait for that download to finish."
            )
            raise DownloadError(msg) from e
        if target.is_file():
            return target
        partial = target.with_name(target.name + ".part")
        _fetch(remote, partial, session or requests.Session())
        if remote.sha256 is not None:
            _check_checksum(partial, label, remote.sha256)
        if check is not None:
            try:
                check(partial)
            except DownloadError:
                partial.unlink()
                raise
        partial.replace(target)
    logger.info("Downloaded the %s to %s", label, target)
    return target


def _fetch(remote: RemoteFile, partial: Path, session: requests.Session) -> None:
    label = remote.label
    offset = partial.stat().st_size if partial.is_file() else 0
    headers = {"User-Agent": USER_AGENT}
    if offset:
        headers["Range"] = f"bytes={offset}-"
        logger.info("Resuming the %s at byte %d", label, offset)
    written = 0
    try:
        with session.get(
            remote.url, headers=headers, stream=True, timeout=DOWNLOAD_TIMEOUT
        ) as response:
            mode = _write_mode(response, offset, partial, label)
            if mode is None:
                return
            written = offset if mode == "ab" else 0
            with partial.open(mode) as file:
                for chunk in response.iter_content(CHUNK_BYTES):
                    written += len(chunk)
                    if written > remote.max_bytes:
                        break
                    file.write(chunk)
    except requests.RequestException as e:
        # The .part file stays, so running the command again resumes.
        logger.warning("Download of the %s failed: %s", label, e)
        msg = f"Downloading the {label} failed ({e}); run the command again to resume."
        raise DownloadError(msg) from e
    if written > remote.max_bytes:
        partial.unlink()
        msg = (
            f"The {label} is larger than the {remote.max_bytes} "
            "bytes its definition allows; the download was deleted."
        )
        raise DownloadError(msg)


def _write_mode(
    response: requests.Response, offset: int, partial: Path, label: str
) -> str | None:
    """How to store the reply: append, start over, or nothing left to fetch."""
    if offset and response.status_code == HTTPStatus.PARTIAL_CONTENT:
        content_range = response.headers.get("Content-Range", "")
        if content_range.startswith(f"bytes {offset}-"):
            return "ab"
        partial.unlink()
        msg = (
            f"The server sent the wrong part of the {label} "
            f"({content_range or 'no Content-Range'}); the partial download "
            "was deleted, run the command again to start over."
        )
        raise DownloadError(msg)
    if offset and response.status_code == HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE:
        # The range starts at or after the end: the file was already complete
        # when the last run stopped. The checks that follow still apply.
        return None
    if response.status_code == HTTPStatus.OK:
        # A fresh download, or a server without range support: the body is
        # the whole file.
        return "wb"
    msg = (
        f"Downloading the {label} failed: the server answered "
        f"HTTP {response.status_code}."
    )
    raise DownloadError(msg)


def _check_checksum(partial: Path, label: str, sha256: str) -> None:
    digest = hashlib.sha256()
    with partial.open("rb") as file:
        while chunk := file.read(CHUNK_BYTES):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        partial.unlink()
        msg = (
            f"The {label} does not match the checksum in its "
            "definition; the download was deleted."
        )
        raise DownloadError(msg)
