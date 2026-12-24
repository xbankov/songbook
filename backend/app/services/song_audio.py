"""Rules for the single audio recording stored per song."""

import os
import uuid
from pathlib import Path, PurePath
from typing import BinaryIO

MAX_AUDIO_BYTES = 50 * 1024 * 1024
MAX_AUDIO_LABEL = "50 MB"

# The browser recorder produces WebM. The other formats cover recordings made
# elsewhere. Each type is sent explicitly when serving, so a stored file is
# never interpreted as HTML or SVG.
AUDIO_MEDIA_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
    ".webm": "audio/webm",
}
ALLOWED_AUDIO_LABEL = ", ".join(AUDIO_MEDIA_TYPES)

_CHUNK_BYTES = 1024 * 1024


class AudioTooLargeError(Exception):
    """The upload is larger than MAX_AUDIO_BYTES."""


def audio_extension(filename: str) -> str | None:
    """Return the lowercase extension when it is a supported audio format."""
    extension = PurePath(filename).suffix.lower()
    return extension if extension in AUDIO_MEDIA_TYPES else None


def stored_audio_name(song_id: uuid.UUID, name: object) -> str | None:
    """Return the file name when it is one this song's upload could have made.

    Song metadata can be written by API clients, so the stored name is not
    trusted as a path. Only `<song id><extension>` inside the upload folder
    is accepted.
    """
    if not isinstance(name, str) or PurePath(name).name != name:
        return None
    path = PurePath(name)
    if path.stem != str(song_id) or not path.suffix:
        return None
    return name


def upload_path(upload_dir: str, name: str) -> str:
    """Return the absolute path of `name` inside `upload_dir`.

    File names are built from request values, so the joined path is checked
    to stay inside the upload folder before any file operation uses it.
    Raises ValueError when it does not.
    """
    # CodeQL recognises realpath followed by startswith as a safe path check,
    # but not the same check written with pathlib.
    base = os.path.realpath(upload_dir)
    path = os.path.realpath(os.path.join(base, name))  # noqa: PTH118  see above
    if not path.startswith(base + os.sep):
        msg = f"Audio file name {name!r} leaves the upload folder"
        raise ValueError(msg)
    return path


def save_capped(source: BinaryIO, destination: str | Path, max_bytes: int) -> int:
    """Copy `source` to `destination` in chunks and return the size written.

    Raises AudioTooLargeError as soon as the copy passes `max_bytes`; the
    caller removes the partial file.
    """
    written = 0
    with Path(destination).open("wb") as target:
        while chunk := source.read(_CHUNK_BYTES):
            written += len(chunk)
            if written > max_bytes:
                raise AudioTooLargeError
            target.write(chunk)
    return written
