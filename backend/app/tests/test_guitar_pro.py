"""Reading title and artist from Guitar Pro files."""

import io
import struct
import time
import zipfile

import pytest

from app.services import guitar_pro
from app.services.guitar_pro import GuitarProError, GuitarProInfo, read_info
from app.tests.guitar_pro_files import (
    bcfs_image,
    bcfz_compress,
    binary_tab,
    gp7_tab,
    gpx_tab,
    score_xml,
)


@pytest.mark.parametrize("version", ["gp3", "gp4", "gp5"])
def test_reads_the_header_of_guitar_pro_3_to_5(version):
    data = binary_tab("Jarní tání", "Žlutý pes", version)

    assert read_info(data, f".{version}") == GuitarProInfo("Jarní tání", "Žlutý pes")


def test_reads_utf8_text_in_a_binary_header():
    data = binary_tab("Těžká", "Pes", encoding="utf-8")

    assert read_info(data, ".gp5").title == "Těžká"


def test_reads_the_score_of_guitar_pro_7():
    assert read_info(gp7_tab("Riff & Roll", "Band"), ".gp") == GuitarProInfo(
        "Riff & Roll", "Band"
    )


@pytest.mark.parametrize("compressed", [True, False])
def test_reads_the_score_of_guitar_pro_6(compressed):
    data = gpx_tab("Six Strings", "Band", compressed=compressed)

    assert read_info(data, ".gpx") == GuitarProInfo("Six Strings", "Band")


def test_reads_a_guitar_pro_6_score_that_spans_several_sectors():
    long_title = "T" * 5000
    image = b"BCFS" + bcfs_image(
        {"misc.xml": b"<x/>", "score.gpif": score_xml(long_title, "Band")}
    )

    assert read_info(bcfz_compress(image), ".gpx").title == long_title


def test_a_large_guitar_pro_6_score_is_read_quickly():
    # About 500 KB of notes, a large real score. A 25 MB upload of such files
    # is read twice (preview, then import) behind a 90 s proxy timeout, so
    # one file has a budget of about 1 s. Reading bit by bit took longer.
    notes = b"".join(
        b'<Note id="%d"><Properties><Fret>%d</Fret></Properties></Note>\n' % (i, i % 13)
        for i in range(8000)
    )
    score = score_xml("Big", "Band").replace(b"</GPIF>", notes + b"</GPIF>")
    data = bcfz_compress(b"BCFS" + bcfs_image({"score.gpif": score}))

    started = time.perf_counter()
    info = read_info(data, ".gpx")
    elapsed = time.perf_counter() - started

    assert info == GuitarProInfo("Big", "Band")
    assert elapsed < 1.0


def test_empty_fields_are_returned_empty():
    assert read_info(gp7_tab("  ", ""), ".gp") == GuitarProInfo("", "")


@pytest.mark.parametrize(
    ("data", "extension", "message"),
    [
        (b"", ".gp5", "ends too early"),
        (b"\x05hello" + b"\x00" * 40, ".gp5", "not a Guitar Pro 3-5"),
        (binary_tab("Song", "Band")[:40], ".gp4", "ends too early"),
        (b"PK not really", ".gp", "not a Guitar Pro 7"),
        (b"RIFF....", ".gpx", "not a Guitar Pro 6"),
        (b"BCFZ\x10", ".gpx", "ends too early"),
        (b"BCFS" + bytes(0x2000), ".gpx", "no score"),
    ],
)
def test_unreadable_files_raise_a_clear_error(data, extension, message):
    with pytest.raises(GuitarProError, match=message):
        read_info(data, extension)


def test_a_damaged_info_field_is_rejected():
    data = bytearray(binary_tab("Song", "Band"))
    # Claim a 200-character title in a 5-byte field.
    data[31 + 4] = 200

    with pytest.raises(GuitarProError, match="damaged"):
        read_info(bytes(data), ".gp5")


def test_a_gp7_file_without_a_score_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("VERSION", "7.0")

    with pytest.raises(GuitarProError, match="no score"):
        read_info(buffer.getvalue(), ".gp")


def test_a_score_that_is_not_gpif_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("Content/score.gpif", "<html/>")

    with pytest.raises(GuitarProError, match="no score"):
        read_info(buffer.getvalue(), ".gp")


def test_score_xml_entities_are_not_expanded():
    xml = (
        b'<?xml version="1.0"?><!DOCTYPE GPIF [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b"<GPIF><Score><Title>&x;</Title><Artist>A</Artist></Score></GPIF>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("Content/score.gpif", xml)

    info = read_info(buffer.getvalue(), ".gp")

    assert "root" not in info.title


def test_a_gp7_score_over_the_limit_is_rejected(monkeypatch):
    monkeypatch.setattr(guitar_pro, "MAX_SCORE_XML_BYTES", 100)

    with pytest.raises(GuitarProError, match="too large"):
        read_info(gp7_tab("T" * 200, "Band"), ".gp")


def test_a_gpx_that_unpacks_too_large_is_rejected():
    data = b"BCFZ" + struct.pack("<i", guitar_pro.MAX_GPX_UNPACKED_BYTES + 1)

    with pytest.raises(GuitarProError, match="too large"):
        read_info(data + b"\x00" * 16, ".gpx")


def test_a_gpx_back_reference_before_the_start_is_rejected():
    # Flag 1, word size 1, offset 1 with nothing unpacked yet.
    data = b"BCFZ" + struct.pack("<i", 10) + bytes([0b10001110, 0])

    with pytest.raises(GuitarProError, match="damaged"):
        read_info(data, ".gpx")


def test_a_gpx_of_empty_literals_is_rejected():
    # Zero bits read as literals of size 0, which add nothing.
    data = b"BCFZ" + struct.pack("<i", 1) + bytes(1000)

    with pytest.raises(GuitarProError, match="damaged"):
        read_info(data, ".gpx")


def test_a_gpx_empty_back_reference_is_rejected():
    # A literal of one byte, then flag 1, word size 1, offset 1, size 0.
    data = b"BCFZ" + struct.pack("<i", 10) + bytes([0b01000000, 0b10110001, 0b10000000])

    with pytest.raises(GuitarProError, match="damaged"):
        read_info(data, ".gpx")


def test_a_gpx_sector_outside_the_file_is_rejected():
    image = bytearray(bcfs_image({"score.gpif": score_xml("Song", "Band")}))
    struct.pack_into("<i", image, 0x1000 + 0x94, 99)

    with pytest.raises(GuitarProError, match="damaged"):
        read_info(b"BCFS" + bytes(image), ".gpx")


def test_an_unknown_extension_is_rejected():
    with pytest.raises(GuitarProError, match="Unsupported"):
        read_info(b"data", ".gp8")
