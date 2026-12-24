"""Read the title and artist from a Guitar Pro file.

Only the song information is read, not the notation: the browser renders the
tab itself. Every format is parsed from untrusted bytes, so each read checks
its bounds and the containers (.gpx, .gp) have a size limit once unpacked.
"""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass
from io import BytesIO

from lxml import etree

# The score XML inside a .gpx or .gp container; real scores are far smaller.
MAX_SCORE_XML_BYTES = 16 * 1024 * 1024
# A .gpx container unpacks to the score plus a few small resources.
MAX_GPX_UNPACKED_BYTES = 32 * 1024 * 1024

_GPX_SECTOR = 0x1000
_GPX_INT_BYTES = 4
_GPX_FILE_ENTRY = 2
_GPX_NAME_LENGTH = 127
_GPX_SIZE_OFFSET = 0x8C
_GPX_SECTORS_OFFSET = 0x94


class GuitarProError(Exception):
    """The file is not a Guitar Pro file this reader understands."""


@dataclass(frozen=True)
class GuitarProInfo:
    title: str
    artist: str


def read_info(data: bytes, extension: str) -> GuitarProInfo:
    """Title and artist (stripped, possibly empty) of a .gp3/.gp4/.gp5/.gpx/.gp."""
    if extension in (".gp3", ".gp4", ".gp5"):
        return _read_binary_header(data)
    if extension == ".gpx":
        return _read_score_xml(_gpx_score(data))
    if extension == ".gp":
        return _read_score_xml(_zip_score(data))
    msg = f"Unsupported Guitar Pro format {extension}."
    raise GuitarProError(msg)


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.position = 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.position + count > len(self.data):
            msg = "The file ends too early."
            raise GuitarProError(msg)
        chunk = self.data[self.position : self.position + count]
        self.position += count
        return chunk

    def byte(self) -> int:
        return self.take(1)[0]

    def int32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]


def _read_binary_header(data: bytes) -> GuitarProInfo:
    """GP3 to GP5 start with a version string and then the song information.

    Each information field is a 4-byte size, then a 1-byte text length and
    the text padded to size - 1 bytes. Title comes first, artist third.
    """
    reader = _Reader(data)
    version = _sized_text(reader, reader.byte(), 30)
    if not version.startswith("FICHIER GUITAR"):
        msg = "This is not a Guitar Pro 3-5 file."
        raise GuitarProError(msg)
    title = _info_field(reader)
    _info_field(reader)  # subtitle
    artist = _info_field(reader)
    return GuitarProInfo(title=title.strip(), artist=artist.strip())


def _info_field(reader: _Reader) -> str:
    size = reader.int32()
    if size < 1:
        msg = "The song information is damaged."
        raise GuitarProError(msg)
    return _sized_text(reader, reader.byte(), size - 1)


def _sized_text(reader: _Reader, length: int, padded: int) -> str:
    raw = reader.take(padded)
    if length > padded:
        msg = "The song information is damaged."
        raise GuitarProError(msg)
    return _decode(raw[:length])


def _decode(raw: bytes) -> str:
    """Guitar Pro 3-5 store text in the Windows code page of the author.

    The library is mostly Central European, so Windows-1250 is the fallback,
    as in the ChordPro batch import; UTF-8 is tried first because it rarely
    decodes by accident.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1250", errors="replace")


def _zip_score(data: bytes) -> bytes:
    try:
        archive = zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile as e:
        msg = "This is not a Guitar Pro 7 or later file."
        raise GuitarProError(msg) from e
    with archive:
        try:
            info = archive.getinfo("Content/score.gpif")
        except KeyError as e:
            msg = "The file has no score."
            raise GuitarProError(msg) from e
        if info.flag_bits & 0x1:
            msg = "Encrypted files are not supported."
            raise GuitarProError(msg)
        try:
            with archive.open(info) as member:
                # Do not trust the declared size: read at most one byte over.
                score = member.read(MAX_SCORE_XML_BYTES + 1)
        except (zipfile.BadZipFile, OSError, EOFError) as e:
            msg = "The score cannot be unpacked."
            raise GuitarProError(msg) from e
    if len(score) > MAX_SCORE_XML_BYTES:
        msg = "The score is too large."
        raise GuitarProError(msg)
    return score


def _gpx_score(data: bytes) -> bytes:
    """Unpack the score from a Guitar Pro 6 container.

    The container is a file system of 4 KB sectors ("BCFS"), usually
    compressed with a bit-level back-reference scheme ("BCFZ").
    """
    header = data[:4]
    if header == b"BCFZ":
        unpacked = _bcfz_decompress(data[4:])
        if unpacked[:4] != b"BCFS":
            msg = "This is not a Guitar Pro 6 file."
            raise GuitarProError(msg)
        return _bcfs_file(unpacked[4:], "score.gpif")
    if header == b"BCFS":
        return _bcfs_file(data[4:], "score.gpif")
    msg = "This is not a Guitar Pro 6 file."
    raise GuitarProError(msg)


# Each byte value with its bits in reverse order.
_REVERSED_BYTE = bytes(int(f"{value:08b}"[::-1], 2) for value in range(256))


class _BitReader:
    """Read bit fields from a byte string, most significant bit first.

    A field is cut out of the bytes it spans in one step: BCFZ reads a field
    for every few output bytes, and a step per bit made large files slow.
    """

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.bit = 0
        self.end = len(data) * 8

    def read(self, count: int) -> int:
        """Read count bits, most significant bit first."""
        end = self.bit + count
        if end > self.end:
            msg = "The file ends too early."
            raise GuitarProError(msg)
        first = self.bit >> 3
        last = (end + 7) >> 3
        chunk = int.from_bytes(self.data[first:last], "big")
        self.bit = end
        return (chunk >> (last * 8 - end)) & ((1 << count) - 1)

    def read_reversed(self, count: int) -> int:
        """Read count bits (at most 16), least significant bit first."""
        value = self.read(count)
        flipped = (_REVERSED_BYTE[value & 0xFF] << 8) | _REVERSED_BYTE[value >> 8]
        return flipped >> (16 - count)

    def read_bytes(self, count: int) -> bytes:
        """Read count whole bytes, which need not start on a byte boundary."""
        return self.read(count * 8).to_bytes(count, "big")


def _bcfz_decompress(data: bytes) -> bytes:
    if len(data) < _GPX_INT_BYTES:
        msg = "The file ends too early."
        raise GuitarProError(msg)
    expected = struct.unpack("<i", data[:_GPX_INT_BYTES])[0]
    if expected < 0 or expected > MAX_GPX_UNPACKED_BYTES:
        msg = "The file is too large once unpacked."
        raise GuitarProError(msg)
    bits = _BitReader(data[_GPX_INT_BYTES:])
    out = bytearray()
    # Every step must add bytes: a real encoder never writes an empty literal
    # or back-reference, and allowing them lets a small file of zero bits
    # keep the loop busy for minutes without making progress.
    while len(out) < expected:
        if bits.read(1):
            word_size = bits.read(4)
            offset = bits.read_reversed(word_size)
            size = bits.read_reversed(word_size)
            start = len(out) - offset
            if offset == 0 or size == 0 or start < 0:
                msg = "The file is damaged."
                raise GuitarProError(msg)
            out += out[start : start + min(offset, size)]
        else:
            count = bits.read_reversed(2)
            if count == 0:
                msg = "The file is damaged."
                raise GuitarProError(msg)
            out += bits.read_bytes(count)
    return bytes(out[:expected])


def _bcfs_file(data: bytes, wanted: str) -> bytes:
    sector_count = len(data) // _GPX_SECTOR
    for entry in range(1, sector_count):
        offset = entry * _GPX_SECTOR
        if _int_at(data, offset) != _GPX_FILE_ENTRY:
            continue
        raw_name = data[offset + 4 : offset + 4 + _GPX_NAME_LENGTH]
        name = raw_name.split(b"\x00", 1)[0].decode("latin-1")
        if name != wanted:
            continue
        size = _int_at(data, offset + _GPX_SIZE_OFFSET)
        if size < 0 or size > MAX_SCORE_XML_BYTES:
            msg = "The score is too large."
            raise GuitarProError(msg)
        content = bytearray()
        pointer = offset + _GPX_SECTORS_OFFSET
        # The sector list ends with 0 or at the end of this entry's sector.
        while pointer + 4 <= offset + _GPX_SECTOR and len(content) < size:
            sector = _int_at(data, pointer)
            if sector == 0:
                break
            if sector < 0 or sector >= sector_count:
                msg = "The file is damaged."
                raise GuitarProError(msg)
            start = sector * _GPX_SECTOR
            content += data[start : start + _GPX_SECTOR]
            pointer += 4
        if len(content) < size:
            msg = "The file is damaged."
            raise GuitarProError(msg)
        return bytes(content[:size])
    msg = "The file has no score."
    raise GuitarProError(msg)


def _int_at(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        msg = "The file ends too early."
        raise GuitarProError(msg)
    return struct.unpack_from("<i", data, offset)[0]


def _read_score_xml(score: bytes) -> GuitarProInfo:
    # No DTDs, entities or network: the XML comes from an uploaded file.
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
    )
    try:
        root = etree.fromstring(score, parser)
    except etree.XMLSyntaxError as e:
        msg = "The score is not valid XML."
        raise GuitarProError(msg) from e
    if root.tag != "GPIF":
        msg = "The file has no score."
        raise GuitarProError(msg)
    return GuitarProInfo(
        title=(root.findtext("Score/Title") or "").strip(),
        artist=(root.findtext("Score/Artist") or "").strip(),
    )
