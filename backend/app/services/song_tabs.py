"""Upload rules for song scores and tabs: Guitar Pro, MusicXML and MIDI."""

import hashlib
import io
import uuid
import zipfile
import zlib
from datetime import UTC, datetime
from pathlib import PurePath
from typing import IO

from lxml import etree

from app.models.song import SongTab
from app.services.midi_score import InvalidMidiFileError, check_midi, midi_to_musicxml

MAX_TAB_BYTES = 10 * 1024 * 1024
MAX_TAB_LABEL = "10 MB"
MAX_TABS_PER_SONG = 20

MUSICXML_FORMAT = "musicxml"
COMPRESSED_MUSICXML_FORMAT = "mxl"
MIDI_FORMAT = "midi"
# Extension -> stored format. Plain `.xml` is stored as MusicXML because the
# upload is only accepted after its content was checked.
TAB_FORMATS = {
    ".gp3": "gp3",
    ".gp4": "gp4",
    ".gp5": "gp5",
    ".gpx": "gpx",
    ".gp": "gp",
    ".musicxml": MUSICXML_FORMAT,
    ".xml": MUSICXML_FORMAT,
    ".mxl": COMPRESSED_MUSICXML_FORMAT,
    ".mid": MIDI_FORMAT,
    ".midi": MIDI_FORMAT,
}
UNSUPPORTED_TAB_MESSAGE = (
    "Choose a Guitar Pro, MusicXML or MIDI file "
    "(.gp3, .gp4, .gp5, .gpx, .gp, .musicxml, .xml, .mxl, .mid or .midi)."
)

MUSICXML_ROOTS = frozenset({"score-partwise", "score-timewise"})
MXL_CONTAINER = "META-INF/container.xml"
# A real container.xml is a few hundred bytes. The cap stops a small,
# highly compressed container from inflating to gigabytes while it is parsed.
MAX_MXL_CONTAINER_BYTES = 64 * 1024
# MusicXML names its root element within the first few hundred bytes, after
# the XML declaration and DOCTYPE. Reading no more than this bounds the work
# for a file that starts with a huge run of comments or whitespace, which
# matters most for a compressed score that would otherwise be inflated whole.
MAX_XML_HEAD_BYTES = 1024 * 1024
ZIP_ENCRYPTED_FLAG = 0x1


class InvalidScoreFileError(ValueError):
    """The upload has a score extension but its content does not match it."""


def tab_format(filename: str) -> str | None:
    """Return the stored format for a supported file name, else None."""
    extension = PurePath(filename).suffix.lower()
    return TAB_FORMATS.get(extension)


def tab_checksum(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def check_tab_content(file_format: str, content: bytes) -> None:
    """Raise InvalidScoreFileError when the content does not match its format.

    Guitar Pro files are binary and are left to the player to read. MIDI
    files are converted once here, so a file that cannot be played later is
    refused at upload.
    """
    if file_format == MUSICXML_FORMAT:
        if _xml_root(io.BytesIO(content)) not in MUSICXML_ROOTS:
            msg = (
                "This file is not a MusicXML score. "
                "Export the score as MusicXML and try again."
            )
            raise InvalidScoreFileError(msg)
    elif file_format == COMPRESSED_MUSICXML_FORMAT:
        if not _is_compressed_musicxml(content):
            msg = (
                "This .mxl file is not a compressed MusicXML score. "
                "Export the score as MusicXML and try again."
            )
            raise InvalidScoreFileError(msg)
    elif file_format == MIDI_FORMAT:
        try:
            check_midi(content)
        except InvalidMidiFileError as error:
            raise InvalidScoreFileError(str(error)) from error


def playable_score(tab: SongTab) -> bytes:
    """Return bytes the score player can open: MusicXML for a MIDI file.

    Raises InvalidScoreFileError when a stored MIDI file cannot be converted.
    """
    if tab.format != MIDI_FORMAT:
        return tab.content
    title = PurePath(tab.filename).stem or tab.filename
    try:
        return midi_to_musicxml(tab.content, title)
    except InvalidMidiFileError as error:
        raise InvalidScoreFileError(str(error)) from error


def _parse_events(source: IO[bytes]) -> etree.iterparse:
    # Uploads are untrusted: never load a DTD, expand entities or fetch
    # anything from the network while reading them.
    return etree.iterparse(
        source,
        events=("start",),
        load_dtd=False,
        no_network=True,
        resolve_entities=False,
        huge_tree=False,
    )


def _xml_root(source: IO[bytes]) -> str | None:
    """Return the local name of the root element, or None if not XML.

    Only the first MAX_XML_HEAD_BYTES are read; a document whose root
    element starts later is treated as not XML.
    """
    head = io.BytesIO(source.read(MAX_XML_HEAD_BYTES))
    try:
        for _event, element in _parse_events(head):
            return etree.QName(element).localname
    except etree.XMLSyntaxError:
        return None
    return None


def _mxl_rootfile(archive: zipfile.ZipFile) -> str | None:
    """Return the score path named by the archive's container.xml."""
    with archive.open(MXL_CONTAINER) as container:
        try:
            for _event, element in _parse_events(container):
                if etree.QName(element).localname == "rootfile":
                    return element.get("full-path")
        except etree.XMLSyntaxError:
            return None
    return None


def _readable_member(archive: zipfile.ZipFile, name: str) -> bool:
    """Whether the archive holds the member and it is not encrypted."""
    try:
        info = archive.getinfo(name)
    except KeyError:
        return False
    # zipfile raises RuntimeError when opening an encrypted member, and a
    # score that needs a password cannot be played anyway.
    return not info.flag_bits & ZIP_ENCRYPTED_FLAG


def _is_compressed_musicxml(content: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if not _readable_member(archive, MXL_CONTAINER):
                return False
            # zipfile never returns more than the declared size of a member,
            # so checking that size bounds what gets inflated.
            if archive.getinfo(MXL_CONTAINER).file_size > MAX_MXL_CONTAINER_BYTES:
                return False
            rootfile = _mxl_rootfile(archive)
            if rootfile is None or not _readable_member(archive, rootfile):
                return False
            # Only the first MAX_XML_HEAD_BYTES of the score are inflated.
            with archive.open(rootfile) as score:
                return _xml_root(score) in MUSICXML_ROOTS
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        EOFError,
        # Raised for a compression method that zipfile cannot read.
        NotImplementedError,
    ):
        return False


def build_tab(
    song_id: uuid.UUID, filename: str, content: bytes, *, is_default: bool
) -> SongTab:
    """A new tab row; the caller checks the file name, content and limits first."""
    file_format = tab_format(filename)
    if file_format is None:
        msg = f"Not a supported score file name: {filename!r}"
        raise ValueError(msg)
    return SongTab(
        id=uuid.uuid4(),
        song_id=song_id,
        filename=filename,
        format=file_format,
        size=len(content),
        checksum=tab_checksum(content),
        content=content,
        is_default=is_default,
        created_at=datetime.now(UTC),
    )
