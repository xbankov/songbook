"""Converting MIDI files to MusicXML for the score player."""

import contextlib

import mido
import pytest
from lxml import etree

from app.services import midi_score
from app.services.midi_score import InvalidMidiFileError, midi_to_musicxml
from app.tests.midi_files import TICKS_PER_BEAT, midi_bytes, note, two_track_midi


def _convert(content: bytes) -> etree._Element:
    return etree.fromstring(midi_to_musicxml(content, "Study"))


def _single_track(*, ticks_per_beat: int = TICKS_PER_BEAT, file_type: int = 1):
    midi = mido.MidiFile(type=file_type, ticks_per_beat=ticks_per_beat)
    return midi, midi.add_track()


def _texts(score: etree._Element, path: str) -> list[str]:
    return [element.text for element in score.iterfind(path)]


def _assert_measures_are_full(score: etree._Element) -> None:
    """Every voice in every measure adds up to the measure length."""
    beats, beat_type = 4, 4
    for part in score.iterfind("part"):
        for measure in part.iterfind("measure"):
            time = measure.find("attributes/time")
            if time is not None:
                beats = int(time.findtext("beats"))
                beat_type = int(time.findtext("beat-type"))
            length = beats * midi_score.DIVISIONS * 4 // beat_type
            totals: dict[str, int] = {}
            for element in measure.iterfind("note"):
                if element.find("chord") is not None:
                    continue
                voice = element.findtext("voice")
                totals[voice] = totals.get(voice, 0) + int(element.findtext("duration"))
            assert totals
            assert all(total == length for total in totals.values())


def test_two_tracks_become_two_parts_with_their_instruments():
    score = _convert(two_track_midi())

    assert score.findtext("work/work-title") == "Study"
    assert _texts(score, "part-list/score-part/part-name") == ["Melody", "Bass"]
    # MusicXML numbers programs and channels from 1.
    assert _texts(score, "part-list/score-part/midi-instrument/midi-program") == [
        "41",
        "34",
    ]
    assert _texts(score, "part-list/score-part/midi-instrument/midi-channel") == [
        "1",
        "2",
    ]
    assert len(score.findall("part")) == 2
    _assert_measures_are_full(score)


def test_tempo_time_signature_and_clefs_are_kept():
    score = _convert(two_track_midi())
    melody, bass = score.findall("part")

    first = melody.find("measure")
    assert first.findtext("attributes/time/beats") == "3"
    assert first.findtext("attributes/time/beat-type") == "4"
    assert first.find("direction/sound").get("tempo") == "100"
    assert first.findtext("attributes/clef/sign") == "G"
    assert bass.find("measure").findtext("attributes/clef/sign") == "F"
    # The tempo is written once, in the first part only.
    assert len(score.findall(".//sound")) == 1


def test_first_note_has_the_right_pitch():
    score = _convert(two_track_midi())

    pitch = score.find("part/measure/note/pitch")
    assert pitch.findtext("step") == "C"
    assert pitch.findtext("octave") == "4"


def test_sharps_are_written_with_alter():
    midi, track = _single_track()
    note(track, 61, 1)

    pitch = _convert(midi_bytes(midi)).find("part/measure/note/pitch")

    assert pitch.findtext("step") == "C"
    assert pitch.findtext("alter") == "1"


def test_a_note_across_a_bar_line_is_tied():
    midi, track = _single_track()
    note(track, 60, 2, after=3)

    score = _convert(midi_bytes(midi))
    first, second = score.findall("part/measure")[:2]

    last_in_first = first.findall("note")[-1]
    first_in_second = second.find("note")
    assert last_in_first.find("tie").get("type") == "start"
    assert first_in_second.find("tie").get("type") == "stop"
    assert first_in_second.findtext("pitch/step") == "C"
    _assert_measures_are_full(score)


def test_a_long_note_is_split_into_tied_values():
    midi, track = _single_track()
    midi.tracks[0].append(
        mido.MetaMessage("time_signature", numerator=5, denominator=4)
    )
    note(track, 60, 5)

    measure = _convert(midi_bytes(midi)).find("part/measure")

    notes = measure.findall("note")
    assert [n.findtext("type") for n in notes] == ["whole", "quarter"]
    assert [t.get("type") for t in notes[0].findall("tie")] == ["start"]
    assert [t.get("type") for t in notes[1].findall("tie")] == ["stop"]


def test_overlapping_notes_with_different_lengths_use_two_voices():
    midi, track = _single_track()
    track.append(mido.Message("note_on", note=48, velocity=90, time=0))
    note(track, 64, 1)
    note(track, 65, 1)
    track.append(mido.Message("note_off", note=48, time=TICKS_PER_BEAT * 2))

    score = _convert(midi_bytes(midi))
    measure = score.find("part/measure")

    assert set(_texts(measure, "note/voice")) == {"1", "2"}
    assert measure.find("backup") is not None
    _assert_measures_are_full(score)


def test_notes_with_the_same_start_and_end_form_a_chord():
    midi, track = _single_track()
    for pitch in (60, 64, 67):
        track.append(mido.Message("note_on", note=pitch, velocity=90, time=0))
    for index, pitch in enumerate((60, 64, 67)):
        track.append(
            mido.Message(
                "note_off", note=pitch, time=TICKS_PER_BEAT if not index else 0
            )
        )

    measure = _convert(midi_bytes(midi)).find("part/measure")
    notes = measure.findall("note")[:3]

    assert [n.find("chord") is not None for n in notes] == [False, True, True]
    assert {n.findtext("voice") for n in notes} == {"1"}


def test_note_on_with_zero_velocity_ends_a_note():
    midi, track = _single_track()
    track.append(mido.Message("note_on", note=60, velocity=90, time=0))
    track.append(mido.Message("note_on", note=60, velocity=0, time=TICKS_PER_BEAT))

    first = _convert(midi_bytes(midi)).find("part/measure/note")

    assert first.findtext("duration") == str(midi_score.DIVISIONS)


def test_a_note_without_note_off_ends_with_its_track():
    midi, track = _single_track()
    track.append(mido.Message("note_on", note=60, velocity=90, time=0))
    track.append(mido.MetaMessage("end_of_track", time=TICKS_PER_BEAT * 2))

    first = _convert(midi_bytes(midi)).find("part/measure/note")

    assert first.findtext("type") == "half"


def test_notes_snap_to_the_sixteenth_note_grid():
    midi, track = _single_track()
    # Slightly early and slightly short, as when a person plays.
    note(track, 60, 0.95, after=0.98)

    measure = _convert(midi_bytes(midi)).find("part/measure")
    rest, played = measure.findall("note")[:2]

    assert rest.find("rest") is not None
    assert rest.findtext("duration") == str(midi_score.DIVISIONS)
    assert played.findtext("duration") == str(midi_score.DIVISIONS)


def test_drums_get_a_percussion_part_on_channel_ten():
    midi, track = _single_track()
    note(track, 36, 1, channel=9)
    note(track, 38, 1, channel=9)

    score = _convert(midi_bytes(midi))

    assert _texts(score, "part-list/score-part/part-name") == ["Drums"]
    assert score.findtext(".//midi-channel") == "10"
    assert score.findtext("part/measure/attributes/clef/sign") == "percussion"


def test_one_track_with_two_channels_becomes_two_parts():
    midi, track = _single_track(file_type=0)
    track.append(mido.MetaMessage("track_name", name="Band"))
    track.append(mido.Message("note_on", note=60, velocity=90, channel=0))
    track.append(mido.Message("note_on", note=36, velocity=90, channel=1))
    track.append(mido.Message("note_off", note=60, channel=0, time=TICKS_PER_BEAT))
    track.append(mido.Message("note_off", note=36, channel=1))

    score = _convert(midi_bytes(midi))

    assert _texts(score, "part-list/score-part/part-name") == [
        "Band (channel 1)",
        "Band (channel 2)",
    ]


def test_parts_get_separate_channels_even_when_the_file_reuses_one():
    midi = mido.MidiFile(ticks_per_beat=TICKS_PER_BEAT)
    for _ in range(2):
        note(midi.add_track(), 60, 1, channel=0)

    score = _convert(midi_bytes(midi))

    assert _texts(score, ".//midi-channel") == ["1", "2"]


def test_a_time_signature_change_is_written_at_the_next_bar_line():
    midi, track = _single_track()
    for _ in range(4):
        note(track, 60, 1)
    track.append(mido.MetaMessage("time_signature", numerator=3, denominator=4))
    for _ in range(3):
        note(track, 62, 1)

    score = _convert(midi_bytes(midi))
    measures = score.findall("part/measure")

    assert len(measures) == 2
    assert measures[1].findtext("attributes/time/beats") == "3"
    _assert_measures_are_full(score)


def test_an_invalid_time_signature_is_ignored():
    midi, track = _single_track()
    track.append(mido.MetaMessage("time_signature", numerator=3, denominator=32))
    note(track, 60, 1)

    measure = _convert(midi_bytes(midi)).find("part/measure")

    assert measure.findtext("attributes/time/beats") == "4"
    assert measure.findtext("attributes/time/beat-type") == "4"


def test_part_names_are_escaped_and_shortened():
    midi, track = _single_track()
    track.append(mido.MetaMessage("track_name", name="<Lead> & " + "x" * 200))
    note(track, 60, 1)

    name = _convert(midi_bytes(midi)).findtext("part-list/score-part/part-name")

    assert name.startswith("<Lead> & ")
    assert len(name) == midi_score.MAX_PART_NAME


@pytest.mark.parametrize(
    "content",
    [b"", b"not a midi file", b"MThd\x00\x00\x00\x06", b"RIFF\x00\x00\x00\x00WAVE"],
)
def test_content_that_is_not_midi_is_rejected(content):
    with pytest.raises(InvalidMidiFileError, match="not a readable MIDI file"):
        midi_to_musicxml(content, "Study")


def test_a_truncated_file_never_raises_anything_else():
    content = two_track_midi()

    for length in range(len(content)):
        with contextlib.suppress(InvalidMidiFileError):
            midi_to_musicxml(content[:length], "Study")


def test_a_file_without_notes_is_rejected():
    midi, track = _single_track()
    track.append(mido.MetaMessage("track_name", name="Empty"))

    with pytest.raises(InvalidMidiFileError, match="no notes"):
        midi_to_musicxml(midi_bytes(midi), "Study")


def test_frame_based_timing_is_rejected():
    content = bytearray(two_track_midi())
    # Header bytes 12-13 hold the division; the top bit marks SMPTE timing.
    content[12:14] = b"\xe7\x28"

    with pytest.raises(InvalidMidiFileError, match="frame-based timing"):
        midi_to_musicxml(bytes(content), "Study")


def test_a_type_2_file_is_rejected():
    midi, track = _single_track(file_type=2)
    note(track, 60, 1)

    with pytest.raises(InvalidMidiFileError, match="type 2"):
        midi_to_musicxml(midi_bytes(midi), "Study")


def test_a_file_over_the_size_limit_is_rejected(monkeypatch):
    content = two_track_midi()
    monkeypatch.setattr(midi_score, "MAX_MIDI_BYTES", len(content) - 1)

    with pytest.raises(InvalidMidiFileError, match="too large"):
        midi_to_musicxml(content, "Study")


def test_a_file_with_too_many_notes_is_rejected(monkeypatch):
    monkeypatch.setattr(midi_score, "MAX_MIDI_NOTES", 5)

    with pytest.raises(InvalidMidiFileError, match="too many notes"):
        midi_to_musicxml(two_track_midi(), "Study")


def test_a_note_far_in_the_future_is_rejected_as_too_long():
    midi, track = _single_track()
    note(track, 60, 1, after=4 * (midi_score.MAX_MIDI_MEASURES + 1))

    with pytest.raises(InvalidMidiFileError, match="too long"):
        midi_to_musicxml(midi_bytes(midi), "Study")


def test_many_overlapping_notes_are_rejected_before_writing_the_score():
    # Thousands of notes that start together and end one sixteenth apart
    # would each need their own voice in every measure.
    midi, track = _single_track()
    count = 5_000
    for index in range(count):
        track.append(mido.Message("note_on", note=index % 128, velocity=90, time=0))
    for index in range(count):
        track.append(
            mido.Message("note_off", note=index % 128, time=TICKS_PER_BEAT // 4)
        )

    with pytest.raises(InvalidMidiFileError, match="too many overlapping notes"):
        midi_to_musicxml(midi_bytes(midi), "Study")


def test_voices_up_to_the_limit_are_written():
    midi, track = _single_track()
    limit = midi_score.MAX_VOICES_PER_PART
    for index in range(limit):
        track.append(mido.Message("note_on", note=60 + index, velocity=90, time=0))
    for index in range(limit):
        track.append(
            mido.Message("note_off", note=60 + index, time=TICKS_PER_BEAT // 4)
        )

    score = _convert(midi_bytes(midi))

    assert set(_texts(score, ".//note/voice")) == {
        str(number) for number in range(1, limit + 1)
    }


def test_too_many_parts_for_the_length_are_rejected(monkeypatch):
    monkeypatch.setattr(midi_score, "MAX_SCORE_MEASURES", 3)

    with pytest.raises(InvalidMidiFileError, match="too many parts or voices"):
        midi_to_musicxml(two_track_midi(), "Study")
