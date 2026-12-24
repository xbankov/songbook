"""Convert MIDI files to MusicXML so the score player can show and play them.

The player reads Guitar Pro and MusicXML but not MIDI, so a stored MIDI file
is converted on the server each time it is played. The original file stays
untouched for download. Notation from MIDI is approximate: notes snap to a
sixteenth-note grid, there is no key signature, and overlapping notes with
different lengths go into separate voices.
"""

import bisect
import io
import itertools
from dataclasses import dataclass, field

import mido
from lxml import etree
from mido.midifiles.meta import KeySignatureError

# Divisions per quarter note. Four puts every note on a sixteenth-note grid.
DIVISIONS = 4
# A whole song is rarely more than a few hundred kilobytes as MIDI. mido
# builds a Python object per event, so the cap keeps memory and time bounded.
MAX_MIDI_BYTES = 1024 * 1024
MAX_MIDI_LABEL = "1 MB"
MAX_MIDI_NOTES = 20_000
MAX_MIDI_MEASURES = 2_000
# Each voice is written out in every measure, so voices and parts multiply
# the work. A hostile file can stack thousands of overlapping notes into
# thousands of voices; real songs use a handful per part.
MAX_VOICES_PER_PART = 16
# Measures written over all voices of all parts.
MAX_SCORE_MEASURES = 100_000
MAX_PART_NAME = 100
# MIDI channel 10 (index 9) is reserved for drums in General MIDI.
SEPARATE_PATTERNS_TYPE = 2  # the MIDI file type that is not one song
# A header value from here on means SMPTE frame timing, which has no beats to
# build measures from.
SMPTE_TIMING = 0x8000
DRUM_CHANNEL = 9
MELODIC_CHANNELS = tuple(channel for channel in range(16) if channel != DRUM_CHANNEL)
DEFAULT_TEMPO = 500_000  # microseconds per quarter note, 120 BPM
BASS_CLEF_BELOW = 55  # average MIDI pitch under G3 gets a bass clef
VALID_BEAT_TYPES = frozenset({1, 2, 4, 8, 16})
MAX_BEATS = 32

STEPS = (
    ("C", 0),
    ("C", 1),
    ("D", 0),
    ("D", 1),
    ("E", 0),
    ("F", 0),
    ("F", 1),
    ("G", 0),
    ("G", 1),
    ("A", 0),
    ("A", 1),
    ("B", 0),
)
# Written note values that fit the grid, longest first:
# (divisions, MusicXML type, dotted).
NOTE_VALUES = (
    (16, "whole", False),
    (12, "half", True),
    (8, "half", False),
    (6, "quarter", True),
    (4, "quarter", False),
    (3, "eighth", True),
    (2, "eighth", False),
    (1, "16th", False),
)

NOT_MIDI_MESSAGE = (
    "This file is not a readable MIDI file. "
    "Export the song as a standard MIDI file (.mid) and try again."
)


class InvalidMidiFileError(ValueError):
    """The upload cannot be read or converted as a MIDI file."""


@dataclass(frozen=True)
class _Note:
    start: int  # in divisions
    end: int
    pitch: int


@dataclass
class _Part:
    name: str
    channel: int
    program: int
    notes: list[_Note] = field(default_factory=list)


@dataclass(frozen=True)
class _Measure:
    start: int
    length: int
    beats: int
    beat_type: int
    show_time: bool
    tempo: float | None  # BPM when the tempo changes in this measure


@dataclass(frozen=True)
class _Chord:
    start: int
    end: int
    pitches: tuple[int, ...]


@dataclass(frozen=True)
class _Segment:
    """Part of a chord, or a rest, that fits inside one measure."""

    start: int
    end: int
    pitches: tuple[int, ...] = ()  # empty for a rest
    tie_from_previous: bool = False
    tie_to_next: bool = False


@dataclass
class _Song:
    parts: list[_Part]
    time_signatures: list[tuple[int, int, int]]  # (divisions, beats, beat type)
    tempos: list[tuple[int, int]]  # (divisions, microseconds per quarter)


@dataclass
class _TrackNotes:
    """What one track plays, with times in ticks."""

    track_name: str = ""
    # The program each channel had when its first note started.
    programs: dict[int, int] = field(default_factory=dict)
    # Notes as (start, end, pitch), in the order they end.
    by_channel: dict[int, list[tuple[int, int, int]]] = field(default_factory=dict)

    def add(self, channel: int, note: tuple[int, int, int]) -> None:
        self.by_channel.setdefault(channel, []).append(note)


@dataclass(frozen=True)
class _WrittenNote:
    """One note element of the score: a pitch, or a rest without one."""

    pitch: int | None
    duration: int
    note_type: str
    dotted: bool
    voice: int
    in_chord: bool = False
    tie_stop: bool = False
    tie_start: bool = False


def check_midi(content: bytes) -> None:
    """Raise InvalidMidiFileError when the content cannot be converted."""
    midi_to_musicxml(content, "MIDI")


def midi_to_musicxml(content: bytes, title: str) -> bytes:
    """Return a MusicXML score with one part per MIDI track and channel."""
    midi = _read_midi(content)
    song = _collect(midi)
    end = max(note.end for part in song.parts for note in part.notes)
    measures = _measures(song, end)
    voices = [_voices(part.notes) for part in song.parts]
    written = sum(max(len(part_voices), 1) for part_voices in voices) * len(measures)
    if written > MAX_SCORE_MEASURES:
        msg = (
            "This MIDI file has too many parts or voices for its length to "
            f"convert (the limit is {MAX_SCORE_MEASURES:,} measures over all "
            "parts and voices)."
        )
        raise InvalidMidiFileError(msg)
    return _write_score(title, song.parts, voices, measures)


def _read_midi(content: bytes) -> mido.MidiFile:
    if len(content) > MAX_MIDI_BYTES:
        msg = f"This MIDI file is too large to convert. The limit is {MAX_MIDI_LABEL}."
        raise InvalidMidiFileError(msg)
    try:
        midi = mido.MidiFile(file=io.BytesIO(content))
    # mido reports damaged or truncated files with these errors; any of them
    # means the bytes are not a MIDI file the player can use.
    except (OSError, EOFError, ValueError, IndexError, KeySignatureError) as error:
        raise InvalidMidiFileError(NOT_MIDI_MESSAGE) from error
    if midi.type == SEPARATE_PATTERNS_TYPE:
        msg = (
            "This is a type 2 MIDI file, which holds separate patterns instead "
            "of one song. Export it as a type 0 or type 1 MIDI file."
        )
        raise InvalidMidiFileError(msg)
    if not 0 < midi.ticks_per_beat < SMPTE_TIMING:
        msg = (
            "This MIDI file uses frame-based timing, which cannot be shown as "
            "notation. Export it with beat-based timing."
        )
        raise InvalidMidiFileError(msg)
    return midi


def _quantize(tick: int, ticks_per_beat: int) -> int:
    """Round a tick to the nearest grid step, with integer math only."""
    return (tick * DIVISIONS * 2 + ticks_per_beat) // (ticks_per_beat * 2)


def _collect(midi: mido.MidiFile) -> _Song:
    parts: list[_Part] = []
    note_count = 0
    for track in midi.tracks:
        notes = _track_notes(track)
        for channel in sorted(notes.by_channel):
            raw = notes.by_channel[channel]
            note_count += len(raw)
            if note_count > MAX_MIDI_NOTES:
                msg = (
                    "This MIDI file has too many notes to convert "
                    f"(the limit is {MAX_MIDI_NOTES:,})."
                )
                raise InvalidMidiFileError(msg)
            name = _part_name(
                notes.track_name, channel, len(parts), len(notes.by_channel)
            )
            parts.append(
                _Part(
                    name=name,
                    channel=channel,
                    program=notes.programs[channel],
                    notes=[_quantized_note(note, midi.ticks_per_beat) for note in raw],
                )
            )
    if not parts:
        msg = "This MIDI file has no notes to play."
        raise InvalidMidiFileError(msg)
    time_signatures, tempos = _timing(midi)
    return _Song(parts, time_signatures, tempos)


def _track_notes(track: mido.MidiTrack) -> _TrackNotes:
    result = _TrackNotes()
    tick = 0
    programs: dict[int, int] = {}
    # Start ticks of the notes still sounding, by channel and pitch.
    open_notes: dict[tuple[int, int], list[int]] = {}
    for message in track:
        tick += message.time
        kind = message.type
        if kind == "track_name" and not result.track_name:
            result.track_name = message.name.strip()
        elif kind == "program_change":
            programs[message.channel] = message.program
        elif kind == "note_on" and message.velocity > 0:
            key = (message.channel, message.note)
            open_notes.setdefault(key, []).append(tick)
            result.programs.setdefault(
                message.channel, programs.get(message.channel, 0)
            )
        # A note_on without velocity ends a note, like note_off.
        elif kind in ("note_off", "note_on"):
            starts = open_notes.get((message.channel, message.note))
            if starts:
                result.add(message.channel, (starts.pop(0), tick, message.note))

    # A note still sounding when its track ends stops there.
    for (channel, pitch), starts in open_notes.items():
        for start in starts:
            result.add(channel, (start, tick, pitch))
    return result


def _quantized_note(note: tuple[int, int, int], ticks_per_beat: int) -> _Note:
    start, end, pitch = note
    grid_start = _quantize(start, ticks_per_beat)
    # A very short note still gets one grid step so it is heard.
    grid_end = max(_quantize(end, ticks_per_beat), grid_start + 1)
    return _Note(grid_start, grid_end, pitch)


def _timing(
    midi: mido.MidiFile,
) -> tuple[list[tuple[int, int, int]], list[tuple[int, int]]]:
    """The time signatures and tempos of all tracks, as `_Song` holds them."""
    time_signatures: list[tuple[int, int, int]] = []
    tempos: list[tuple[int, int]] = []
    for track in midi.tracks:
        tick = 0
        for message in track:
            tick += message.time
            position = _quantize(tick, midi.ticks_per_beat)
            if message.type == "time_signature":
                time_signatures.append(
                    (position, message.numerator, message.denominator)
                )
            elif message.type == "set_tempo" and message.tempo > 0:
                tempos.append((position, message.tempo))
    return time_signatures, tempos


def _part_name(track_name: str, channel: int, index: int, channels: int) -> str:
    if track_name:
        name = track_name
    elif channel == DRUM_CHANNEL:
        name = "Drums"
    else:
        name = f"Track {index + 1}"
    if channels > 1 and track_name:
        # A type 0 file keeps every instrument in one named track.
        name = f"{name} (channel {channel + 1})"
    return name[:MAX_PART_NAME]


def _measures(song: _Song, end: int) -> list[_Measure]:
    signatures = sorted(song.time_signatures, key=lambda item: item[0])
    tempos = sorted(song.tempos, key=lambda item: item[0])
    measures: list[_Measure] = []
    beats, beat_type = 4, 4
    shown: tuple[int, int] | None = None
    tempo = DEFAULT_TEMPO
    written_tempo: int | None = None
    sig_index = tempo_index = 0
    position = 0

    while position < end:
        if len(measures) >= MAX_MIDI_MEASURES:
            msg = (
                "This MIDI file is too long to convert "
                f"(the limit is {MAX_MIDI_MEASURES:,} measures)."
            )
            raise InvalidMidiFileError(msg)
        # A time signature change takes effect at the next bar line.
        while sig_index < len(signatures) and signatures[sig_index][0] <= position:
            _tick, new_beats, new_type = signatures[sig_index]
            if 1 <= new_beats <= MAX_BEATS and new_type in VALID_BEAT_TYPES:
                beats, beat_type = new_beats, new_type
            sig_index += 1
        length = beats * DIVISIONS * 4 // beat_type
        # A tempo change inside a measure is moved to its start: the player
        # only reads tempo marks at bar lines in this simple score.
        while tempo_index < len(tempos) and tempos[tempo_index][0] < position + length:
            tempo = tempos[tempo_index][1]
            tempo_index += 1
        measures.append(
            _Measure(
                start=position,
                length=length,
                beats=beats,
                beat_type=beat_type,
                show_time=shown != (beats, beat_type),
                tempo=None if tempo == written_tempo else round(60_000_000 / tempo, 2),
            )
        )
        shown = (beats, beat_type)
        written_tempo = tempo
        position += length
    return measures


def _voices(notes: list[_Note]) -> list[list[_Chord]]:
    """Group notes into chords and chords into voices that never overlap."""
    grouped: dict[tuple[int, int], set[int]] = {}
    for note in notes:
        grouped.setdefault((note.start, note.end), set()).add(note.pitch)
    chords = [
        _Chord(start, end, tuple(sorted(pitches)))
        for (start, end), pitches in grouped.items()
    ]
    chords.sort(key=lambda chord: (chord.start, chord.start - chord.end))

    voices: list[list[_Chord]] = []
    for chord in chords:
        for voice in voices:
            if voice[-1].end <= chord.start:
                voice.append(chord)
                break
        else:
            # Checked while grouping, because the search above grows with
            # the number of voices.
            if len(voices) >= MAX_VOICES_PER_PART:
                msg = (
                    "This MIDI file has too many overlapping notes to convert "
                    f"(the limit is {MAX_VOICES_PER_PART} voices per part)."
                )
                raise InvalidMidiFileError(msg)
            voices.append([chord])
    return voices


def _segments(voice: list[_Chord], measure: _Measure) -> list[_Segment]:
    """Chords and filling rests for one voice in one measure."""
    measure_end = measure.start + measure.length
    segments: list[_Segment] = []
    position = measure.start
    # Chords in a voice never overlap, so their ends are sorted too.
    first = bisect.bisect_right(voice, measure.start, key=lambda chord: chord.end)
    for chord in itertools.islice(voice, first, None):
        if chord.start >= measure_end:
            break
        start = max(chord.start, measure.start)
        end = min(chord.end, measure_end)
        if start > position:
            segments.append(_Segment(position, start))
        segments.append(
            _Segment(
                start,
                end,
                chord.pitches,
                tie_from_previous=chord.start < measure.start,
                tie_to_next=chord.end > measure_end,
            )
        )
        position = end
    if segments and position < measure_end:
        segments.append(_Segment(position, measure_end))
    return segments


def _note_values(duration: int) -> list[tuple[int, str, bool]]:
    """Split a duration into written note values, longest first."""
    values = []
    remaining = duration
    while remaining > 0:
        value = next(item for item in NOTE_VALUES if item[0] <= remaining)
        values.append(value)
        remaining -= value[0]
    return values


def _write_score(
    title: str,
    parts: list[_Part],
    voices: list[list[list[_Chord]]],
    measures: list[_Measure],
) -> bytes:
    score = etree.Element("score-partwise", version="4.0")
    work = etree.SubElement(score, "work")
    etree.SubElement(work, "work-title").text = title
    identification = etree.SubElement(score, "identification")
    encoding = etree.SubElement(identification, "encoding")
    etree.SubElement(encoding, "software").text = "Songbook MIDI conversion"

    part_list = etree.SubElement(score, "part-list")
    melodic_index = 0
    for number, part in enumerate(parts, start=1):
        part_id = f"P{number}"
        if part.channel == DRUM_CHANNEL:
            channel = DRUM_CHANNEL
        else:
            # Each part gets its own channel when possible, so muting or
            # soloing one track in the player does not affect another.
            channel = MELODIC_CHANNELS[melodic_index % len(MELODIC_CHANNELS)]
            melodic_index += 1
        score_part = etree.SubElement(part_list, "score-part", id=part_id)
        etree.SubElement(score_part, "part-name").text = part.name
        instrument = etree.SubElement(
            score_part, "score-instrument", id=f"{part_id}-I1"
        )
        etree.SubElement(instrument, "instrument-name").text = part.name
        midi_instrument = etree.SubElement(
            score_part, "midi-instrument", id=f"{part_id}-I1"
        )
        etree.SubElement(midi_instrument, "midi-channel").text = str(channel + 1)
        etree.SubElement(midi_instrument, "midi-program").text = str(part.program + 1)

    for number, (part, part_voices) in enumerate(
        zip(parts, voices, strict=True), start=1
    ):
        _write_part(
            etree.SubElement(score, "part", id=f"P{number}"),
            part,
            part_voices,
            measures,
            with_tempo=number == 1,
        )

    return etree.tostring(
        score, xml_declaration=True, encoding="UTF-8", pretty_print=False
    )


def _clef(part: _Part) -> tuple[str, int]:
    if part.channel == DRUM_CHANNEL:
        return "percussion", 2
    average = sum(note.pitch for note in part.notes) / len(part.notes)
    return ("F", 4) if average < BASS_CLEF_BELOW else ("G", 2)


def _write_part(
    part_element: etree._Element,
    part: _Part,
    voices: list[list[_Chord]],
    measures: list[_Measure],
    *,
    with_tempo: bool,
) -> None:
    for number, measure in enumerate(measures, start=1):
        measure_element = etree.SubElement(part_element, "measure", number=str(number))
        if number == 1 or measure.show_time:
            _write_attributes(measure_element, part, measure, first=number == 1)
        if with_tempo and measure.tempo is not None:
            _write_tempo(measure_element, measure.tempo)

        written_voice = False
        for voice_number, voice in enumerate(voices, start=1):
            segments = _segments(voice, measure)
            if not segments:
                continue
            if written_voice:
                backup = etree.SubElement(measure_element, "backup")
                etree.SubElement(backup, "duration").text = str(measure.length)
            for segment in segments:
                _write_segment(measure_element, segment, voice_number)
            written_voice = True
        if not written_voice:
            rest = _Segment(measure.start, measure.start + measure.length)
            _write_segment(measure_element, rest, 1)


def _write_attributes(
    measure_element: etree._Element, part: _Part, measure: _Measure, *, first: bool
) -> None:
    attributes = etree.SubElement(measure_element, "attributes")
    if first:
        etree.SubElement(attributes, "divisions").text = str(DIVISIONS)
        key = etree.SubElement(attributes, "key")
        etree.SubElement(key, "fifths").text = "0"
    time = etree.SubElement(attributes, "time")
    etree.SubElement(time, "beats").text = str(measure.beats)
    etree.SubElement(time, "beat-type").text = str(measure.beat_type)
    if first:
        sign, line = _clef(part)
        clef = etree.SubElement(attributes, "clef")
        etree.SubElement(clef, "sign").text = sign
        etree.SubElement(clef, "line").text = str(line)


def _write_tempo(measure_element: etree._Element, bpm: float) -> None:
    text = f"{bpm:g}"
    direction = etree.SubElement(measure_element, "direction", placement="above")
    direction_type = etree.SubElement(direction, "direction-type")
    metronome = etree.SubElement(direction_type, "metronome")
    etree.SubElement(metronome, "beat-unit").text = "quarter"
    etree.SubElement(metronome, "per-minute").text = text
    etree.SubElement(direction, "sound", tempo=text)


def _write_segment(
    measure_element: etree._Element, segment: _Segment, voice: int
) -> None:
    values = _note_values(segment.end - segment.start)
    pitches = segment.pitches or (None,)
    for index, (duration, note_type, dotted) in enumerate(values):
        tie_stop = segment.tie_from_previous or index > 0
        tie_start = segment.tie_to_next or index < len(values) - 1
        for chord_index, pitch in enumerate(pitches):
            note = _WrittenNote(
                pitch=pitch,
                duration=duration,
                note_type=note_type,
                dotted=dotted,
                voice=voice,
                in_chord=chord_index > 0,
                # Rests are never tied.
                tie_stop=tie_stop and pitch is not None,
                tie_start=tie_start and pitch is not None,
            )
            _write_note(measure_element, note)


def _write_note(measure_element: etree._Element, note: _WrittenNote) -> None:
    element = etree.SubElement(measure_element, "note")
    if note.in_chord:
        etree.SubElement(element, "chord")
    if note.pitch is None:
        etree.SubElement(element, "rest")
    else:
        step, alter = STEPS[note.pitch % 12]
        pitch_element = etree.SubElement(element, "pitch")
        etree.SubElement(pitch_element, "step").text = step
        if alter:
            etree.SubElement(pitch_element, "alter").text = str(alter)
        etree.SubElement(pitch_element, "octave").text = str(note.pitch // 12 - 1)
    etree.SubElement(element, "duration").text = str(note.duration)
    ties = [
        kind for kind, on in (("stop", note.tie_stop), ("start", note.tie_start)) if on
    ]
    for kind in ties:
        etree.SubElement(element, "tie", type=kind)
    etree.SubElement(element, "voice").text = str(note.voice)
    etree.SubElement(element, "type").text = note.note_type
    if note.dotted:
        etree.SubElement(element, "dot")
    if ties:
        notations = etree.SubElement(element, "notations")
        for kind in ties:
            etree.SubElement(notations, "tied", type=kind)
