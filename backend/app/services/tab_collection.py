"""Bulk import of a Guitar Pro collection: one song per file.

The browser uploads the files twice, first for a dry run and then for the
import of the chosen rows, like the ChordPro batch import. Each file is
matched to a library song by title and artist; a file without a match
creates a new song with no lyrics. Reading and planning are deterministic,
so both passes agree without keeping state on the server.
"""

from __future__ import annotations

import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePath
from typing import TYPE_CHECKING, BinaryIO

from app.services.batch_import import (
    BatchImportError,
    Upload,
    identity,
    title_from_name,
    unpack_members,
)
from app.services.guitar_pro import GuitarProError, read_info
from app.services.song_tabs import (
    MAX_TAB_BYTES,
    MAX_TAB_LABEL,
    MAX_TABS_PER_SONG,
    tab_checksum,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping, Sequence

# The frontend web server accepts request bodies up to 52 MB.
MAX_COLLECTION_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_COLLECTION_UPLOAD_LABEL = "50 MB"
MAX_COLLECTION_FILES = 500  # uploaded files plus zip members
MAX_COLLECTION_UNPACKED_BYTES = 100 * 1024 * 1024
# Only Guitar Pro files name their title and artist in a form read_info
# understands, so scores in other formats are rejected here.
GUITAR_PRO_EXTENSIONS = (".gp3", ".gp4", ".gp5", ".gpx", ".gp")

NEW = "new"
MATCHED = "matched"
DUPLICATE = "duplicate"
UNREADABLE = "unreadable"
REJECTED = "rejected"


@dataclass
class TabEntry:
    """One file of the upload and what importing it would do."""

    index: int
    filename: str
    title: str = "Unknown"
    artist: str = "Unknown"
    data: bytes = b""
    checksum: str = ""
    error: str | None = None
    status: str = NEW
    # The library song the file attaches to.
    song_id: uuid.UUID | None = None
    # The earlier entry whose new song this file attaches to.
    same_as: int | None = None

    def preview(self) -> dict:
        return {
            "index": self.index,
            "filename": self.filename,
            "title": self.title,
            "artist": self.artist,
            "status": self.status,
            "song_id": str(self.song_id) if self.song_id else None,
            "same_as": self.same_as,
            "error": self.error,
        }


def collect_uploads(files: Sequence[tuple[str, BinaryIO]]) -> list[Upload]:
    """Read the uploaded files, with zip members in place of their archive.

    The files are read from their spooled copies on disk, one at a time, so
    a large zip is never held in memory as a whole.
    """
    uploads: list[Upload] = []
    unpacked = 0
    for raw_name, stream in files:
        name = _clean_name(raw_name)
        if name.lower().endswith(".zip"):
            members = _unpack(name, stream)
        else:
            data = stream.read(MAX_TAB_BYTES + 1)
            members = [
                (
                    Upload(name, b"", _too_large())
                    if len(data) > MAX_TAB_BYTES
                    else Upload(name, data)
                )
            ]
        unpacked += sum(len(member.data) for member in members)
        if unpacked > MAX_COLLECTION_UNPACKED_BYTES:
            msg = "The upload is too large once unpacked."
            raise BatchImportError(msg)
        uploads.extend(members)
        if len(uploads) > MAX_COLLECTION_FILES:
            msg = f"Too many files (max {MAX_COLLECTION_FILES})."
            raise BatchImportError(msg)
    return uploads


def _clean_name(name: str) -> str:
    base = name.replace("\\", "/").strip().rsplit("/", 1)[-1].replace("\x00", "")
    return (base or "tab")[:512]


def _unpack(name: str, stream: BinaryIO) -> list[Upload]:
    try:
        archive = zipfile.ZipFile(stream)
    except zipfile.BadZipFile as e:
        msg = f"{name} is not a readable zip archive."
        raise BatchImportError(msg) from e
    with archive:
        try:
            return unpack_members(
                archive,
                name,
                max_files=MAX_COLLECTION_FILES,
                max_unpacked_bytes=MAX_COLLECTION_UNPACKED_BYTES,
                max_member_bytes=MAX_TAB_BYTES,
            )
        except (zipfile.BadZipFile, OSError, EOFError) as e:
            msg = f"{name} is a damaged zip archive."
            raise BatchImportError(msg) from e


def _too_large() -> str:
    return f"File is too large (max {MAX_TAB_LABEL})."


def read_entries(uploads: Sequence[Upload]) -> list[TabEntry]:
    """Read title and artist of every file; a bad file gets an error."""
    return [_entry(index, upload) for index, upload in enumerate(uploads)]


def _entry(index: int, upload: Upload) -> TabEntry:
    entry = TabEntry(index=index, filename=upload.name)
    entry.title = title_from_name(upload.name)
    if upload.error:
        entry.error = upload.error
        return entry
    extension = PurePath(upload.name).suffix.lower()
    if extension not in GUITAR_PRO_EXTENSIONS:
        entry.error = (
            f"Not a Guitar Pro file: use {', '.join(GUITAR_PRO_EXTENSIONS)} or .zip."
        )
        return entry
    if not upload.data:
        entry.error = "The file is empty."
        return entry
    try:
        info = read_info(upload.data, extension)
    except GuitarProError as e:
        entry.error = f"Could not read this Guitar Pro file: {e}"
        return entry
    if info.title:
        entry.title = info.title[:512]
    entry.artist = (info.artist or "Unknown")[:512]
    entry.data = upload.data
    entry.checksum = tab_checksum(upload.data)
    return entry


def library_matches(
    entries: Iterable[TabEntry], songs: Sequence[tuple[uuid.UUID, str, str]]
) -> dict[tuple[str, str], uuid.UUID]:
    """The library song for each title and artist found in the entries.

    Songs come oldest first, so the first song with a title and artist wins
    when the library already holds the same song twice.
    """
    wanted = {identity(e.title, e.artist) for e in entries if not e.error}
    matches: dict[tuple[str, str], uuid.UUID] = {}
    for song_id, title, artist in songs:
        key = identity(title, artist)
        if key in wanted and key not in matches:
            matches[key] = song_id
    return matches


def plan(
    entries: Sequence[TabEntry],
    matches: Mapping[tuple[str, str], uuid.UUID],
    library_tabs: Mapping[uuid.UUID, set[str]],
) -> None:
    """Set what importing each entry, in order, would do.

    library_tabs holds the checksums of the tabs each matched song has.
    """
    planned: dict[object, set[str]] = defaultdict(set)
    first_new: dict[tuple[str, str], int] = {}
    for entry in entries:
        if entry.error:
            entry.status = UNREADABLE
            continue
        key = identity(entry.title, entry.artist)
        song_id = matches.get(key)
        existing: set[str] = set()
        target: object
        if song_id is not None:
            entry.status = MATCHED
            entry.song_id = song_id
            existing = library_tabs.get(song_id, set())
            target = song_id
        elif key in first_new:
            entry.status = MATCHED
            entry.same_as = first_new[key]
            target = key
        else:
            entry.status = NEW
            first_new[key] = entry.index
            target = key
        if entry.checksum in existing or entry.checksum in planned[target]:
            entry.status = DUPLICATE
            continue
        if len(existing) + len(planned[target]) >= MAX_TABS_PER_SONG:
            entry.status = REJECTED
            entry.error = f"A song can have at most {MAX_TABS_PER_SONG} tabs."
            continue
        planned[target].add(entry.checksum)
