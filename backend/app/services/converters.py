import logging
import re
from typing import Any

from app.models.song import Song, SongVersion
from app.services.music_theory import Chord, ChordQuality, SongModel

logger = logging.getLogger(__name__)


def song_details(song: SongModel) -> list[str]:
    """The filled fields shown under a song's title, for example "Capo: 2"."""
    details = (
        ("Capo", song.capo),
        ("Key", song.key),
        ("Starting note", song.starting_note),
        ("Rhythm", song.rhythm),
    )
    return [f"{name}: {value}" for name, value in details if value]


def _text_lines(parts: list[str | Chord]) -> list[str]:
    """Render one ChordPro line as a chord line over its lyrics.

    Each chord starts above the character it stands before. A chord that
    would touch the previous one moves right, so chords stay readable even
    when they are longer than the lyrics under them.
    """
    lyrics = ""
    chord_line = ""
    for part in parts:
        if isinstance(part, Chord):
            column = len(lyrics)
            if chord_line:
                column = max(column, len(chord_line) + 1)
            chord_line = chord_line.ljust(column) + str(part)
        else:
            lyrics += part
    if not chord_line:
        return [lyrics]
    if not lyrics.strip():
        return [chord_line]
    return [chord_line, lyrics]


def chordpro_to_text(song: SongModel) -> str:
    lines = [f"{song.title} - {song.artist}", *song_details(song), ""]
    for section in song.sections:
        if section.label and section.label != "verse":
            label = section.title or section.label.capitalize()
            lines.append(f"[{label}]")
        for line in section.lines:
            lines.extend(_text_lines(line.parts))
        lines.append("")
    return "\n".join(lines)


def chordpro_to_abc(song: SongModel) -> str:
    abc_lines = ["X:1", f"T:{song.title}", f"C:{song.artist}"]
    if song.key:
        abc_lines.append(f"K:{song.key}")
    else:
        abc_lines.append("K:C")
    abc_lines.append("M:4/4")
    abc_lines.append("L:1/4")
    for section in song.sections:
        for line in section.lines:
            parts = []
            for part in line.parts:
                if isinstance(part, Chord):
                    parts.append(f'"{part!s}"z')
                else:
                    parts.append("z" * len(part))
            if parts:
                abc_lines.append("|" + " ".join(parts) + "|")
    abc_lines.append("")
    return "\n".join(abc_lines)


# LilyPond's default (Dutch) note names: sharps end in "is". Tones are
# stored as sharps, so flats never need their own spelling.
LY_NOTE_NAMES = ("c", "cis", "d", "dis", "e", "f", "fis", "g", "gis", "a", "ais", "b")

# Chord mode modifiers written after the colon, e.g. ``a:m`` or ``g:7``.
LY_CHORD_TYPES: dict[ChordQuality, str] = {
    ChordQuality.major: "",
    ChordQuality.minor: "m",
    ChordQuality.dom7: "7",
    ChordQuality.maj7: "maj7",
    ChordQuality.min7: "m7",
    ChordQuality.minmaj7: "m7+",
    ChordQuality.dim: "dim",
    ChordQuality.aug: "aug",
    ChordQuality.dim7: "dim7",
    ChordQuality.min7b5: "m7.5-",
    ChordQuality.sus2: "sus2",
    ChordQuality.sus4: "sus4",
    ChordQuality.power: "1.5",
    ChordQuality.add4: "5.4",
    ChordQuality.minadd4: "m5.4",
    ChordQuality.add6: "6",
    ChordQuality.minadd6: "m6",
    ChordQuality.maj9: "maj9",
    ChordQuality.dom9: "9",
    ChordQuality.dom9sus4: "9sus4",
    ChordQuality.dom11: "11",
}

# A chord mode step can appear only once, so a chord holding both the fifth
# and the raised fifth has no LilyPond name.
LY_UNSUPPORTED_CHORD_TYPES = frozenset({ChordQuality.dom7adds5})


def _ly_chord(chord: Chord, unsupported: set[str]) -> str:
    """Spell a chord in LilyPond chord mode; collect chords it cannot name."""
    name = LY_NOTE_NAMES[chord.root.value]
    chord_type = (
        LY_CHORD_TYPES.get(chord.quality)
        if isinstance(chord.quality, ChordQuality)
        else None
    )
    if chord_type is None:
        unsupported.add(str(chord))
    elif chord_type:
        name += f":{chord_type}"
    if chord.bass is not None:
        name += f"/{LY_NOTE_NAMES[chord.bass.value]}"
    return name


def chordpro_to_ly(song: SongModel) -> str:
    ly_lines = [
        '\\version "2.24.0"',
        "\\header {",
        f'  title = "{song.title}"',
        f'  composer = "{song.artist}"',
        "}",
        "",
        "\\score {",
        "  <<",
        "    \\new ChordNames {",
        "      \\chordmode {",
    ]
    unsupported: set[str] = set()
    for section in song.sections:
        for line in section.lines:
            chord_strs = []
            for part in line.parts:
                if isinstance(part, Chord):
                    chord_strs.append(_ly_chord(part, unsupported))
            if chord_strs:
                ly_lines.append("        " + " ".join(chord_strs))
    ly_lines += [
        "      }",
        "    }",
        "  >>",
        "  \\layout {}",
        "  \\midi {}",
        "}",
        "",
    ]
    if unsupported:
        logger.warning(
            "LilyPond has no name for chords %s in song %r; wrote their root only",
            ", ".join(sorted(unsupported)),
            song.title,
        )
    return "\n".join(ly_lines)


def transpose_key(key: str | None, interval: int) -> str | None:
    """Transpose a key name such as ``G`` or ``Am``; keep it if unparseable."""
    if not key or not interval:
        return key
    try:
        return str(Chord.parse(key).transpose(interval))
    except KeyError:
        return key


def transpose_chordpro_body(body: str, interval: int) -> str:
    """Transpose bracketed chords and the key directive without dropping tags."""
    if not interval:
        return body

    def replace_chord(match: re.Match) -> str:
        try:
            chord = Chord.parse(match.group(1).strip())
        except KeyError:
            return match.group(0)
        return f"[{chord.transpose(interval)}]"

    def replace_key(match: re.Match) -> str:
        return f"{{key: {transpose_key(match.group(1).strip(), interval)}}}"

    def replace_starting_note(match: re.Match) -> str:
        note = transpose_key(match.group(1).strip(), interval)
        return f"{{starting_note: {note}}}"

    body = re.sub(r"\{key:\s*([^}]+)\}", replace_key, body, flags=re.IGNORECASE)
    body = re.sub(
        r"\{starting_note:\s*([^}]+)\}",
        replace_starting_note,
        body,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\[([^\]]+)\]", replace_chord, body)


METADATA_TAGS = ("title", "artist", "capo", "key")
# One metadata directive per line; "{title: A}{artist: B}" is not split.
_METADATA_LINE = re.compile(
    r"^\s*\{\s*(title|artist|capo|key)\s*:([^{}]*)\}\s*$", re.IGNORECASE
)
_DIRECTIVE_LINE = re.compile(r"^\s*\{[^{}]*\}\s*$")
_SECTION_START = re.compile(r"^\s*\{\s*(start_of_|so[cvbt]\b)", re.IGNORECASE)
_MAX_CAPO = 24
# Column limits in app.models.song.
_MAX_LENGTH = {"title": 512, "artist": 512, "key": 16}


def parse_capo(value: str | None) -> int | None:
    try:
        return int(value) if value else None
    except ValueError:
        return None


def _valid_metadata(tag: str, value: str) -> bool:
    if tag == "capo":
        capo = parse_capo(value)
        return capo is not None and 0 <= capo <= _MAX_CAPO
    return bool(value) and len(value) <= _MAX_LENGTH[tag]


def split_chordpro_metadata(
    body: str, *, keep_invalid: bool = True
) -> tuple[str, dict[str, str]]:
    """Remove ``{title}``, ``{artist}``, ``{capo}`` and ``{key}`` header lines.

    Only the header is touched: the directives and blank lines before the
    first lyric line or section, so a mid-song ``{key: A}`` key change stays.
    A tag with a value that would not fit the song's fields (a non-numeric
    capo, a key longer than the column) is kept in the body, not dropped,
    unless ``keep_invalid`` is false (export, where the fields always win).

    Returns the body without those lines and the first valid value per tag.
    Title, artist, capo and key live in the song's own fields (#37); the tags
    are only added back when a song is exported as ChordPro.
    """
    values: dict[str, str] = {}
    kept: list[str] = []
    in_header = True
    for line in body.replace("\r", "").split("\n"):
        if (
            in_header
            and line.strip()
            and (not _DIRECTIVE_LINE.match(line) or _SECTION_START.match(line))
        ):
            in_header = False
        match = _METADATA_LINE.match(line) if in_header else None
        if match:
            tag, value = match.group(1).lower(), match.group(2).strip()
            if _valid_metadata(tag, value):
                values.setdefault(tag, value)
                continue
            if not keep_invalid:
                continue
        kept.append(line)
    while kept and not kept[0].strip():
        kept.pop(0)
    return "\n".join(kept), values


def _tag_value(tag: str, value: str) -> int | str | None:
    return parse_capo(value) if tag == "capo" else value


def is_unset_field(tag: str, value: object) -> bool:
    """True when a metadata field has no real value yet.

    Blank title/artist/key and the ``Unknown`` title/artist placeholder are
    unset. Capo 0 means "no capo", so only a missing capo is unset.
    """
    if value is None:
        return True
    if tag == "capo":
        return False
    text = str(value).strip()
    return not text or (tag in ("title", "artist") and text == "Unknown")


def absorb_chordpro_metadata(
    body: str, fields: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Strip metadata tags from an incoming ``body`` and fill unset fields.

    Used when a song is saved: a pasted body may carry ``{title}`` etc.
    ``fields`` maps tag names to the values the caller already has. A tag only
    fills a field that is unset (see ``is_unset_field``); real values win.
    """
    clean, tags = split_chordpro_metadata(body)
    resolved = dict(fields)
    for tag in METADATA_TAGS:
        if tag not in resolved or not is_unset_field(tag, resolved[tag]):
            continue
        if tags.get(tag):
            resolved[tag] = _tag_value(tag, tags[tag])
    return clean, resolved


def song_model_from_fields(
    body: str,
    title: str,
    artist: str,
    capo: int | None = 0,
    key: str | None = None,
) -> SongModel:
    """Parse ``body`` but take title/artist/capo/key from the song's fields."""
    return SongModel.from_chordpro(body).model_copy(
        update={"title": title, "artist": artist, "capo": capo or 0, "key": key or None}
    )


def song_model_from_row(song: Song | SongVersion) -> SongModel:
    """Build a ``SongModel`` from a ``Song`` (or ``SongVersion``) row."""
    return song_model_from_fields(
        song.body, song.title, song.artist, song.capo, song.key
    )


def chordpro_body(model: SongModel) -> str:
    """Serialize sections plus optional directives that are not song fields."""
    lines = []
    if model.starting_note:
        lines.append(f"{{starting_note: {model.starting_note}}}")
    if model.rhythm:
        lines.append(f"{{rhythm: {model.rhythm}}}")
    lines.extend(str(section) for section in model.sections)
    return "\n\n".join(lines)


def ensure_chordpro_metadata(
    body: str,
    title: str,
    artist: str,
    capo: int = 0,
    key: str | None = None,
) -> str:
    lines = split_chordpro_metadata(body, keep_invalid=False)[0].split("\n")
    prefix = [f"{{title: {title}}}", f"{{artist: {artist}}}"]
    if capo:
        prefix.append(f"{{capo: {capo}}}")
    if key:
        prefix.append(f"{{key: {key}}}")
    return "\n".join(prefix + lines)


def export_songs_as_chordpro(songs: list[SongModel]) -> str:
    parts = []
    for song in songs:
        parts.append(str(song))
    return "\n\n---\n\n".join(parts)


def parse_bulk_chordpro(text: str) -> list[SongModel]:
    raw_songs = re.split(r"\n---+\n", text)
    songs = []
    for raw in raw_songs:
        raw = raw.strip()
        if raw:
            try:
                songs.append(SongModel.from_chordpro(raw))
            except (KeyError, IndexError, ValueError) as e:
                # One unreadable song must not fail the whole import.
                logger.warning("Skipped a song that is not valid ChordPro: %r", e)
    return songs
