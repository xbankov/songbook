"""Guitar Pro tab upload rules (#182)."""

import hashlib
import os

MAX_TAB_BYTES = 10 * 1024 * 1024
MAX_TAB_LABEL = "10 MB"
MAX_TABS_PER_SONG = 20
ALLOWED_TAB_EXTENSIONS = frozenset({".gp3", ".gp4", ".gp5", ".gpx", ".gp"})


def tab_extension(filename: str) -> str | None:
    """Return the lowercase extension when it is a supported tab format."""
    extension = os.path.splitext(filename)[1].lower()
    return extension if extension in ALLOWED_TAB_EXTENSIONS else None


def tab_checksum(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
