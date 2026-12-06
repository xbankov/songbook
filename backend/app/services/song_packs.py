"""Song packs: open song collections an instance imports on request.

A pack definition is a small JSON file in the repository that says where the
collection lives, under which terms, and how to parse it. The songs
themselves are never part of the repository: each instance downloads the
archive into its own library when the user asks for it.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Literal

import requests
from app.config import settings
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

logger = logging.getLogger(__name__)

DEFINITIONS_DIR = Path(__file__).resolve().parent.parent / "pack_definitions"
# Next to the uploaded audio, so the downloaded archives survive a restart.
CACHE_DIR = Path(settings.upload_dir) / "song-packs"

# Seconds to connect, and to wait for each chunk of the download.
DOWNLOAD_TIMEOUT = (10, 60)
CHUNK_BYTES = 256 * 1024
USER_AGENT = (
    f"Songbook/{settings.app_version} (self-hosted song pack import; "
    "+https://github.com/xbankov/songbook)"
)


class PackError(Exception):
    """A pack cannot be loaded, downloaded or imported; shown to the user."""


class PackDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    # Also the tag of every imported song, so it fits the tag name column.
    name: str = Field(min_length=1, max_length=100)
    # Leaves room in song_sources.source_url for the song's file name.
    url: str = Field(max_length=1024)
    format: Literal["zip"]
    parser: Literal["batch"]
    licence: str = Field(min_length=1, max_length=2000)
    size_bytes: int = Field(gt=0)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("name", "licence")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("https://", "http://")) or any(
            char.isspace() for char in value
        ):
            raise ValueError("must be an http or https URL without spaces")
        return value


def load_packs(directory: Path = DEFINITIONS_DIR) -> dict[str, PackDefinition]:
    """Every pack definition in `directory`, by id.

    A broken definition is a mistake in the repository, so it stops the
    command with the file name instead of being skipped.
    """
    packs: dict[str, PackDefinition] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            pack = PackDefinition.model_validate(json.loads(path.read_text("utf-8")))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise PackError(f"Cannot read the pack definition {path.name}: {e}") from e
        except ValidationError as e:
            raise PackError(f"Invalid pack definition {path.name}: {e}") from e
        if pack.id != path.stem:
            raise PackError(
                f"Pack definition {path.name} has the id {pack.id!r}; "
                "the id must match the file name."
            )
        packs[pack.id] = pack
    return packs


def get_pack(pack_id: str, directory: Path = DEFINITIONS_DIR) -> PackDefinition:
    packs = load_packs(directory)
    try:
        return packs[pack_id]
    except KeyError:
        known = ", ".join(packs) or "none"
        raise PackError(
            f"Unknown song pack {pack_id!r} (available: {known})."
        ) from None


def download_pack(
    pack: PackDefinition,
    cache_dir: Path = CACHE_DIR,
    session: requests.Session | None = None,
) -> Path:
    """The pack's archive, downloaded once into `cache_dir`.

    An interrupted download leaves a ``.part`` file that the next call
    resumes with an HTTP range request, so a large pack is fetched only once
    even on a flaky connection. A lock file keeps two commands from writing
    the same archive at the same time.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    archive = cache_dir / f"{pack.id}.zip"
    if archive.is_file():
        logger.info("Using the cached song pack %s at %s", pack.id, archive)
        return archive

    with open(cache_dir / f"{pack.id}.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise PackError(
                f"The song pack {pack.id} is already being downloaded; "
                "wait for that download to finish."
            ) from e
        if archive.is_file():
            return archive
        partial = cache_dir / f"{pack.id}.zip.part"
        _fetch(pack, partial, session or requests.Session())
        _check_checksum(pack, partial)
        os.replace(partial, archive)
    logger.info("Downloaded the song pack %s to %s", pack.id, archive)
    return archive


def _fetch(pack: PackDefinition, partial: Path, session: requests.Session) -> None:
    offset = partial.stat().st_size if partial.is_file() else 0
    headers = {"User-Agent": USER_AGENT}
    if offset:
        headers["Range"] = f"bytes={offset}-"
        logger.info("Resuming the song pack %s at byte %d", pack.id, offset)
    written = 0
    try:
        with session.get(
            pack.url, headers=headers, stream=True, timeout=DOWNLOAD_TIMEOUT
        ) as response:
            mode = _write_mode(pack, response, offset, partial)
            if mode is None:
                return
            written = offset if mode == "ab" else 0
            with open(partial, mode) as file:
                for chunk in response.iter_content(CHUNK_BYTES):
                    written += len(chunk)
                    if written > pack.size_bytes:
                        break
                    file.write(chunk)
    except requests.RequestException as e:
        # The .part file stays, so running the command again resumes.
        logger.warning("Download of the song pack %s failed: %s", pack.id, e)
        raise PackError(
            f"Downloading the song pack {pack.id} failed ({e}); "
            "run the command again to resume."
        ) from e
    if written > pack.size_bytes:
        partial.unlink()
        raise PackError(
            f"The song pack {pack.id} is larger than the {pack.size_bytes} "
            "bytes its definition allows; the download was deleted."
        )


def _write_mode(
    pack: PackDefinition, response: requests.Response, offset: int, partial: Path
) -> str | None:
    """How to store the reply: append, start over, or nothing left to fetch."""
    if offset and response.status_code == 206:
        content_range = response.headers.get("Content-Range", "")
        if content_range.startswith(f"bytes {offset}-"):
            return "ab"
        partial.unlink()
        raise PackError(
            f"The server sent the wrong part of the song pack {pack.id} "
            f"({content_range or 'no Content-Range'}); the partial download "
            "was deleted, run the command again to start over."
        )
    if offset and response.status_code == 416:
        # The range starts at or after the end: the file was already complete
        # when the last run stopped. The checksum and the zip check follow.
        return None
    if response.status_code == 200:
        # A fresh download, or a server without range support: the body is
        # the whole file.
        return "wb"
    raise PackError(
        f"Downloading the song pack {pack.id} failed: the server answered "
        f"HTTP {response.status_code}."
    )


def _check_checksum(pack: PackDefinition, partial: Path) -> None:
    if pack.sha256 is None:
        return
    digest = hashlib.sha256()
    with open(partial, "rb") as file:
        while chunk := file.read(CHUNK_BYTES):
            digest.update(chunk)
    if digest.hexdigest() != pack.sha256:
        partial.unlink()
        raise PackError(
            f"The song pack {pack.id} does not match the checksum in its "
            "definition; the download was deleted."
        )
