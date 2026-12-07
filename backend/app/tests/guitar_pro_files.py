"""Synthetic Guitar Pro files for tests: only the parts the reader looks at."""

import io
import struct
import zipfile

_VERSIONS = {
    "gp3": "FICHIER GUITAR PRO v3.00",
    "gp4": "FICHIER GUITAR PRO v4.06",
    "gp5": "FICHIER GUITAR PRO v5.00",
}


def binary_tab(
    title: str, artist: str, version: str = "gp5", encoding: str = "cp1250"
) -> bytes:
    """A GP3-GP5 header: version, then title, subtitle and artist fields."""
    name = _VERSIONS[version].encode("ascii")
    data = bytes([len(name)]) + name.ljust(30, b"\x00")
    for value in (title, "", artist, "Album"):
        text = value.encode(encoding)
        data += struct.pack("<i", len(text) + 1) + bytes([len(text)]) + text
    # Stand-in for the notation that follows the header in a real file.
    return data + b"\x00" * 64


def score_xml(title: str, artist: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?><GPIF><Score>'
        f"<Title><![CDATA[{title}]]></Title>"
        "<SubTitle><![CDATA[]]></SubTitle>"
        f"<Artist><![CDATA[{artist}]]></Artist>"
        "</Score></GPIF>"
    ).encode("utf-8")


def gp7_tab(title: str, artist: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("VERSION", "7.0")
        archive.writestr("Content/score.gpif", score_xml(title, artist))
    return buffer.getvalue()


def bcfs_image(files: dict[str, bytes]) -> bytes:
    """A Guitar Pro 6 file system: header sector, then one entry per file."""
    sector = 0x1000
    sectors = [bytes(sector)]
    for name, content in files.items():
        chunks = [content[i : i + sector] for i in range(0, len(content), sector)]
        first = len(sectors) + 1
        entry = bytearray(sector)
        struct.pack_into("<i", entry, 0, 2)
        entry[4 : 4 + len(name)] = name.encode("latin-1")
        struct.pack_into("<i", entry, 0x8C, len(content))
        for position, number in enumerate(range(first, first + len(chunks))):
            struct.pack_into("<i", entry, 0x94 + 4 * position, number)
        sectors.append(bytes(entry))
        sectors.extend(chunk.ljust(sector, b"\x00") for chunk in chunks)
    return b"".join(sectors)


class _BitWriter:
    def __init__(self):
        self.bits: list[int] = []

    def write(self, value: int, count: int) -> None:
        for shift in reversed(range(count)):
            self.bits.append((value >> shift) & 1)

    def write_reversed(self, value: int, count: int) -> None:
        for shift in range(count):
            self.bits.append((value >> shift) & 1)

    def to_bytes(self) -> bytes:
        padded = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(
            int("".join(map(str, padded[i : i + 8])), 2)
            for i in range(0, len(padded), 8)
        )


def bcfz_compress(data: bytes) -> bytes:
    """Compress with literals, and back-references for runs of zero bytes."""
    bits = _BitWriter()
    position = 0
    zeros_behind = 0
    while position < len(data):
        run = 0
        while position + run < len(data) and data[position + run] == 0:
            run += 1
        if run and zeros_behind:
            offset = min(zeros_behind, 0x7FFF)
            size = min(run, offset)
            bits.write(1, 1)
            bits.write(15, 4)
            bits.write_reversed(offset, 15)
            bits.write_reversed(size, 15)
            position += size
            zeros_behind += size
            continue
        chunk = data[position : position + 3]
        bits.write(0, 1)
        bits.write_reversed(len(chunk), 2)
        for byte in chunk:
            bits.write(byte, 8)
        position += len(chunk)
        trailing = len(chunk) - len(chunk.rstrip(b"\x00"))
        zeros_behind = zeros_behind + trailing if trailing == len(chunk) else trailing
    return b"BCFZ" + struct.pack("<i", len(data)) + bits.to_bytes()


def gpx_tab(title: str, artist: str, compressed: bool = True) -> bytes:
    image = b"BCFS" + bcfs_image({"score.gpif": score_xml(title, artist)})
    return bcfz_compress(image) if compressed else image
