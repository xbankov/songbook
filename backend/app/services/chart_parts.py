"""Identify the parts of a big band chart set from file names or titles.

A chart set arrives as one file per part plus an optional full score. Before
the parts can be recognised and merged, each file needs an instrument, its
transposition, clef and place in score order. Names are free text in English
or German, so matching is done on known names and abbreviations, and anything
that does not match is reported as unknown for the user to assign by hand.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath, PureWindowsPath


class PartKind(str, Enum):
    score = "score"
    part = "part"
    unknown = "unknown"


class Family(str, Enum):
    """Sections in big band score order, top to bottom."""

    woodwinds = "woodwinds"
    saxes = "saxes"
    trumpets = "trumpets"
    horns = "horns"
    trombones = "trombones"
    rhythm = "rhythm"
    vocals = "vocals"
    strings = "strings"


FAMILY_ORDER = list(Family)


class Clef(str, Enum):
    treble = "treble"
    bass = "bass"
    alto = "alto"
    percussion = "percussion"
    # Two staves (treble and bass), as in piano, synth and string reductions.
    grand = "grand"


@dataclass(frozen=True)
class Instrument:
    name: str
    family: Family
    # Key name of the instrument: written C sounds as this note.
    transposition: str
    # Semitones from written to sounding pitch, so later steps can convert
    # a part to concert pitch. Guitar and bass sound an octave lower.
    concert_offset: int
    clef: Clef
    aliases: tuple[str, ...]


# Within a family, list order is score order. Aliases are regular
# expressions over the normalised name (lower case, no accents, single
# spaces); they must match whole words.
INSTRUMENTS: tuple[Instrument, ...] = (
    Instrument(
        "Flute",
        Family.woodwinds,
        "C",
        0,
        Clef.treble,
        (r"flute", r"fl", r"flote", r"floete", r"querflote"),
    ),
    Instrument(
        "Clarinet",
        Family.woodwinds,
        "Bb",
        -2,
        Clef.treble,
        (r"clarinet", r"clar", r"cl", r"klarinette", r"klar"),
    ),
    Instrument(
        "Bass Clarinet",
        Family.woodwinds,
        "Bb",
        -14,
        Clef.treble,
        (r"bass ?clarinet", r"bass ?cl", r"bassklarinette"),
    ),
    Instrument(
        "Soprano Sax",
        Family.saxes,
        "Bb",
        -2,
        Clef.treble,
        (r"soprano?( ?sax(ophone?)?)?", r"sop sax"),
    ),
    Instrument(
        "Alto Sax",
        Family.saxes,
        "Eb",
        -9,
        Clef.treble,
        (r"alto?( ?sax(ophone?)?)?",),
    ),
    Instrument(
        "Tenor Sax",
        Family.saxes,
        "Bb",
        -14,
        Clef.treble,
        (r"tenor( ?sax(ophone?)?)?", r"ten sax"),
    ),
    Instrument(
        "Baritone Sax",
        Family.saxes,
        "Eb",
        -21,
        Clef.treble,
        (r"bari(tone?)? ?sax(ophone?)?", r"bari(tone?)?"),
    ),
    Instrument(
        "Trumpet",
        Family.trumpets,
        "Bb",
        -2,
        Clef.treble,
        (r"trumpets?", r"tpts?", r"trp", r"tp", r"trompeten?"),
    ),
    Instrument(
        "Flugelhorn",
        Family.trumpets,
        "Bb",
        -2,
        Clef.treble,
        (r"flugelhorn", r"fluegelhorn", r"flgh?n?"),
    ),
    Instrument(
        "Horn",
        Family.horns,
        "F",
        -7,
        Clef.treble,
        (r"(french )?horns?( in f)?", r"hn", r"waldhorn", r"horner"),
    ),
    Instrument(
        "Trombone",
        Family.trombones,
        "C",
        0,
        Clef.bass,
        (r"trombones?", r"tbns?", r"trb", r"posaunen?", r"pos"),
    ),
    Instrument(
        "Bass Trombone",
        Family.trombones,
        "C",
        0,
        Clef.bass,
        (
            r"bass ?trombone",
            r"bass ?tbn",
            r"b ?tbn",
            r"bass ?trb",
            r"bass ?posaune",
            r"bass ?pos",
        ),
    ),
    Instrument("Tuba", Family.trombones, "C", 0, Clef.bass, (r"tuba",)),
    Instrument(
        "Piano",
        Family.rhythm,
        "C",
        0,
        Clef.grand,
        (r"piano", r"pno", r"pn", r"klavier"),
    ),
    Instrument(
        "Keyboard",
        Family.rhythm,
        "C",
        0,
        Clef.grand,
        (r"keys", r"keyboards?", r"rhodes", r"e ?piano"),
    ),
    Instrument(
        "Synth",
        Family.rhythm,
        "C",
        0,
        Clef.grand,
        (r"synth(esizer)?s?", r"synthesizer", r"syn"),
    ),
    Instrument("Organ", Family.rhythm, "C", 0, Clef.grand, (r"organ", r"orgel")),
    Instrument(
        "Vibraphone",
        Family.rhythm,
        "C",
        0,
        Clef.treble,
        (r"vibes", r"vibraphone?", r"vib"),
    ),
    Instrument(
        "Guitar",
        Family.rhythm,
        "C",
        -12,
        Clef.treble,
        (
            r"guitars?",
            r"gtrs?",
            r"git",
            r"gitarre",
            r"e ?gitarre",
            r"(electric|acoustic) guitar",
        ),
    ),
    Instrument(
        "Bass",
        Family.rhythm,
        "C",
        -12,
        Clef.bass,
        (
            r"bass( ?guitar)?",
            r"(electric|upright|double|string|acoustic) bass",
            r"e ?bass",
            r"bassgitarre",
            r"kontrabass",
        ),
    ),
    Instrument(
        "Drums",
        Family.rhythm,
        "C",
        0,
        Clef.percussion,
        (r"drums?( ?set)?", r"drumset", r"drs", r"dms", r"schlagzeug", r"schlz"),
    ),
    Instrument(
        "Percussion",
        Family.rhythm,
        "C",
        0,
        Clef.percussion,
        (r"percussion", r"perc", r"schlagwerk"),
    ),
    Instrument(
        "Lead Vocal",
        Family.vocals,
        "C",
        0,
        Clef.treble,
        (
            r"(lead )?vocals?",
            r"(lead )?voc",
            r"(lead )?vox",
            r"voice",
            r"gesang",
            r"leadgesang",
        ),
    ),
    Instrument(
        "Backing Vocals",
        Family.vocals,
        "C",
        0,
        Clef.treble,
        (
            r"(backing|background) ?(vocals?|voc|vox)",
            r"bvs?",
            r"bgvs?",
            r"backings?",
            r"chor",
            r"choir",
            r"backgroundgesang",
        ),
    ),
    Instrument(
        "Violin",
        Family.strings,
        "C",
        0,
        Clef.treble,
        (r"violins?", r"vlns?", r"vl", r"violine", r"geige"),
    ),
    Instrument(
        "Viola", Family.strings, "C", 0, Clef.alto, (r"viola", r"vla", r"bratsche")
    ),
    Instrument(
        "Cello",
        Family.strings,
        "C",
        0,
        Clef.bass,
        (r"cello", r"violoncello", r"vc", r"vlc"),
    ),
    Instrument(
        "Strings",
        Family.strings,
        "C",
        0,
        Clef.grand,
        (r"strings", r"str", r"streicher"),
    ),
)

# Names that always mean the full score, even next to an instrument name.
_FULL_SCORE = r"full score|partitur|gesamtpartitur"
# Names that mean the score only when no instrument is named after them, so
# "Trumpet Blues - Score" is the score but "Score - Trumpet" is a part.
_SCORE = r"score|conductor|dirigent|direktion"
# Right after an instrument name these mean a part with cues for leading the
# band, such as "Piano Conductor", which sets often ship instead of a score.
_CONDUCTOR = r"conductor|dirigent|direktion"

# A word may touch a part number ("Tpt1") but not other letters.
_START = r"(?<![a-z])"
_END = r"(?![a-z])"

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5}
# A Roman numeral must stand alone, so a version suffix such as "v2" is not 5.
_NUMBER_AFTER = re.compile(r"\s*(\d{1,2})(?!\d)|\s+(iii|ii|iv|i|v)(?![a-z0-9])")
# "1st Trumpet", "2nd Alto", German "1. Trompete". A bare number before the
# name is not taken, since it is often part of the song title.
_NUMBER_BEFORE = re.compile(r"(?<![\d.])(\d)(?:st|nd|rd|th|\.)\s*$")


def _compile(alternatives: Iterable[str]) -> re.Pattern[str]:
    return re.compile(_START + "(?:" + "|".join(alternatives) + ")" + _END)


_FILE_EXTENSION = re.compile(
    r"\.(pdf|png|jpe?g|tiff?|musicxml|mxl|xml)$", re.IGNORECASE
)
_INSTRUMENT_PATTERNS = tuple((i, _compile(i.aliases)) for i in INSTRUMENTS)
_FULL_SCORE_PATTERN = _compile([_FULL_SCORE])
_SCORE_PATTERN = _compile([_SCORE])
_CONDUCTOR_PATTERN = _compile([_CONDUCTOR])


@dataclass(frozen=True)
class ChartPart:
    """One file of a chart set and what it was identified as.

    Instrument fields are None for the score and for unknown files.
    """

    source: str
    kind: PartKind
    instrument: str | None = None
    number: int | None = None
    family: Family | None = None
    transposition: str | None = None
    concert_offset: int | None = None
    clef: Clef | None = None

    @property
    def label(self) -> str:
        if self.kind is PartKind.score:
            return "Score"
        if self.instrument is None:
            return "Unknown"
        if self.number is None:
            return self.instrument
        return f"{self.instrument} {self.number}"


def normalise_name(name: str) -> str:
    """Reduce a file name or title to lower-case words without accents.

    Folders are stripped only from names with a known file extension: a
    title such as "Piano/Conductor" uses the slash between words, and
    cutting it there would lose the instrument.
    """
    stem = name
    if _FILE_EXTENSION.search(name):
        stem = _FILE_EXTENSION.sub("", PureWindowsPath(PurePosixPath(name).name).name)
    text = stem.replace("♭", "b")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    # Keep a dot after a digit for German ordinals such as "1. Trompete".
    text = re.sub(r"(?<!\d)\.|[^a-z0-9.]+", " ", text)
    return " ".join(text.split())


def _find_number(text: str, match: re.Match[str]) -> int | None:
    after = _NUMBER_AFTER.match(text, match.end())
    if after:
        return int(after.group(1)) if after.group(1) else _ROMAN[after.group(2)]
    before = _NUMBER_BEFORE.search(text[: match.start()])
    if before:
        return int(before.group(1))
    return None


def _find_instrument(text: str) -> tuple[Instrument, re.Match[str]] | None:
    """Return the instrument named last, preferring the longest name.

    The part name usually ends a file name ("Song Title - Bass Trombone"),
    so a word in the song title loses to a later one, and "Bass Trombone"
    wins over "Trombone" and "Bass".
    """
    best: tuple[Instrument, re.Match[str]] | None = None
    for instrument, pattern in _INSTRUMENT_PATTERNS:
        for match in pattern.finditer(text):
            if best is None or (match.end(), match.end() - match.start()) > (
                best[1].end(),
                best[1].end() - best[1].start(),
            ):
                best = (instrument, match)
    return best


def _names_score_last(
    text: str, found: tuple[Instrument, re.Match[str]] | None
) -> bool:
    """Tell if a score word comes after every instrument name.

    The part name usually ends a file name, so an instrument word in the
    song title must not turn "Drum Boogie - Score" into a drum part. A
    conductor word right after the instrument and its part number ("Piano
    Conductor", "Trumpet 1 Conductor") names that part, not the score.
    """
    scores = list(_SCORE_PATTERN.finditer(text))
    if not scores:
        return False
    if found is None:
        return True
    last = scores[-1]
    if last.start() < found[1].end():
        return False
    end = found[1].end()
    number = _NUMBER_AFTER.match(text, end)
    if number:
        end = number.end()
    directly_after = not text[end : last.start()].strip()
    return not (directly_after and _CONDUCTOR_PATTERN.fullmatch(last.group()))


def identify_part(name: str) -> ChartPart:
    """Identify one file of a chart set from its file name or title."""
    text = normalise_name(name)
    found = _find_instrument(text)
    if _FULL_SCORE_PATTERN.search(text) or _names_score_last(text, found):
        return ChartPart(source=name, kind=PartKind.score)
    if found is None:
        return ChartPart(source=name, kind=PartKind.unknown)
    instrument, match = found
    return ChartPart(
        source=name,
        kind=PartKind.part,
        instrument=instrument.name,
        number=_find_number(text, match),
        family=instrument.family,
        transposition=instrument.transposition,
        concert_offset=instrument.concert_offset,
        clef=instrument.clef,
    )


_INSTRUMENT_ORDER = {i.name: index for index, i in enumerate(INSTRUMENTS)}


def _score_order(part: ChartPart) -> tuple[int, int, int, int]:
    if part.kind is PartKind.score:
        return (0, 0, 0, 0)
    if part.instrument is None or part.family is None:
        # Unknown files keep their input order at the end (sorting is stable).
        return (2, 0, 0, 0)
    return (
        1,
        FAMILY_ORDER.index(part.family),
        _INSTRUMENT_ORDER[part.instrument],
        part.number or 0,
    )


def identify_parts(names: Iterable[str]) -> list[ChartPart]:
    """Identify every file of a chart set and return them in score order.

    The score comes first, then the parts by section and instrument (saxes,
    trumpets, trombones, rhythm section, vocals, strings), then unknown files
    in the order they were given.
    """
    return sorted((identify_part(name) for name in names), key=_score_order)
