import logging

import pytest

from app.services.converters import (
    LY_CHORD_TYPES,
    LY_UNSUPPORTED_CHORD_TYPES,
    chordpro_to_ly,
    chordpro_to_text,
    parse_bulk_chordpro,
    song_model_from_fields,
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


def _text_body(body: str) -> str:
    """Export a body as text, without the title header."""
    text = chordpro_to_text(song_model_from_fields(body, "T", "A", None, None))
    return text.split("\n", 2)[2].rstrip("\n")


def test_text_export_puts_each_chord_above_its_word():
    assert _text_body("[Am]Hello [G7]big [Cmaj7]world") == (
        "Am    G7  CMaj7\nHello big world"
    )


def test_text_export_puts_a_chord_in_the_middle_of_a_word():
    assert _text_body("Hel[C]lo") == "   C\nHello"


def test_text_export_keeps_chords_close_together_apart():
    assert _text_body("[C][G]Hi") == "C G\nHi"
    assert _text_body("[Am7]a[G7]b") == "Am7 G7\nab"


def test_text_export_prints_a_chord_only_line_without_empty_lyrics():
    assert _text_body("[C] [G]") == "C G"


def test_text_export_keeps_a_chord_at_the_end_of_the_line():
    assert _text_body("Hi [G]") == "   G\nHi "


def test_text_export_leaves_lines_without_chords_as_they_are():
    assert _text_body("Hello world\n[G]la") == "Hello world\nG\nla"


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


def _song() -> SongModel:
    return SongModel.from_chordpro(
        "{title: Song}\n{artist: Band}\n{capo: 2}\n{key: G}\n{rhythm: 3/4}\n"
        "{start_of_chorus: Refrain}\n[G]\nLa la\n{end_of_chorus}\n\nA verse\n"
    )


def test_text_export_lists_the_filled_details_and_names_the_sections():
    assert chordpro_to_text(_song()).split("\n") == [
        "Song - Band",
        "Capo: 2",
        "Key: G",
        "Rhythm: 3/4",
        "",
        "[Refrain]",
        "G",
        "La la",
        "",
        "A verse",
        "",
    ]


def test_lilypond_export_writes_one_chord_line_per_song_line_with_chords():
    song = SongModel.from_chordpro("{title: Song}\n[C]One [G/B]two\nno chords\n[F]x")

    ly_lines = chordpro_to_ly(song).split("\n")

    assert '  title = "Song"' in ly_lines
    start = ly_lines.index("      \\chordmode {")
    assert ly_lines[start + 1 : start + 4] == ["        c g/b", "        f", "      }"]


def test_an_end_directive_without_a_section_does_not_end_the_next_one():
    song = SongModel.from_chordpro("{end_of_verse}\n[C]One\nTwo\n\n{key: G}\nThree")

    assert [len(section.lines) for section in song.sections] == [2, 1]
    assert song.key == "G"
