"""Small synthetic MIDI files for the MIDI upload and conversion tests."""

import io

import mido

TICKS_PER_BEAT = 480


def midi_bytes(midi: mido.MidiFile) -> bytes:
    buffer = io.BytesIO()
    midi.save(file=buffer)
    return buffer.getvalue()


def note(
    track: mido.MidiTrack,
    pitch: int,
    beats: float,
    *,
    channel: int = 0,
    after: float = 0,
) -> None:
    """Append one note that starts `after` beats after the previous event."""
    track.append(
        mido.Message(
            "note_on",
            note=pitch,
            velocity=90,
            channel=channel,
            time=int(after * TICKS_PER_BEAT),
        )
    )
    track.append(
        mido.Message(
            "note_off", note=pitch, channel=channel, time=int(beats * TICKS_PER_BEAT)
        )
    )


def two_track_midi() -> bytes:
    """A 3/4 melody at 100 BPM on a violin and a held bass note."""
    midi = mido.MidiFile(ticks_per_beat=TICKS_PER_BEAT)
    melody = midi.add_track()
    melody.append(mido.MetaMessage("track_name", name="Melody"))
    melody.append(mido.MetaMessage("set_tempo", tempo=600_000))
    melody.append(mido.MetaMessage("time_signature", numerator=3, denominator=4))
    melody.append(mido.Message("program_change", program=40, channel=0))
    for pitch in (60, 62, 64, 65, 67, 69):
        note(melody, pitch, 1)
    bass = midi.add_track()
    bass.append(mido.MetaMessage("track_name", name="Bass"))
    bass.append(mido.Message("program_change", program=33, channel=1))
    note(bass, 36, 6, channel=1)
    return midi_bytes(midi)
