import logging

import pytest
from app.services.converters import (
    LY_CHORD_TYPES,
    LY_UNSUPPORTED_CHORD_TYPES,
    chordpro_to_ly,
    parse_bulk_chordpro,
    transpose_chordpro_body,
    transpose_key,
)
from app.services.music_theory import ChordQuality, SongModel


def test_bulk_import_skips_an_unreadable_song_and_logs_it(caplog):
    text = "{title: Good}\n[G]Hello\n---\n{title: Broken}\n[G unclosed chord"

    with caplog.at_level(logging.WARNING, logger="app.services.converters"):
        songs = parse_bulk_chordpro(text)

    assert [song.title for song in songs] == ["Good"]
    assert "not valid ChordPro" in caplog.text


def test_transpose_keeps_a_key_or_chord_it_cannot_read():
    assert transpose_key("H#", 2) == "H#"
    assert transpose_key("G", 2) == "A"
    assert transpose_chordpro_body("[x]la [G]la", 2) == "[x]la [A]la"


def _ly_chords(body: str) -> list[str]:
    song = SongModel.from_chordpro("{title: Test}\n" + body)
    output = chordpro_to_ly(song)
    block = output.split("\\chordmode {\n", 1)[1].split("\n      }", 1)[0]
    return block.split()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("[Am]Hello [G7]big [Cmaj7]world", ["a:m", "g:7", "c:maj7"]),
        ("[F#m]One [Bb]two [Dsus4]three [G/B]four", ["fis:m", "ais", "d:sus4", "g/b"]),
        ("[Em7]a [Bdim7]b [F#min7b5]c [E9]d", ["e:m7", "b:dim7", "fis:m7.5-", "e:9"]),
        ("[D/F#]a [Am7/G]b [Eb]c", ["d/fis", "a:m7/g", "dis"]),
    ],
)
def test_lilypond_export_spells_chord_type_accidental_and_bass(body, expected):
    assert _ly_chords(body) == expected


def test_every_chord_type_has_a_lilypond_name_or_is_listed_as_unsupported():
    named = set(LY_CHORD_TYPES)
    assert not named & LY_UNSUPPORTED_CHORD_TYPES
    assert named | LY_UNSUPPORTED_CHORD_TYPES == set(ChordQuality)


def test_lilypond_export_writes_the_root_of_an_unnamed_chord_and_logs_it(caplog):
    with caplog.at_level(logging.WARNING, logger="app.services.converters"):
        chords = _ly_chords("[C7add#5]a [Gxyz/B]b [D]c")

    assert chords == ["c", "g/b", "d"]
    assert "C7add#5" in caplog.text
    assert "Gxyz/B" in caplog.text


def test_lilypond_export_logs_nothing_when_every_chord_has_a_name(caplog):
    with caplog.at_level(logging.WARNING, logger="app.services.converters"):
        _ly_chords("[Am]a [G/B]b")

    assert caplog.text == ""
