import logging

from app.services.converters import (
    parse_bulk_chordpro,
    transpose_chordpro_body,
    transpose_key,
)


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
