"""Import songs from pisnicky-akordy.cz (#50).

The site prints chords on their own lines above the lyrics, wrapped in
``#songtext pre``. The parser turns that layout into inline ChordPro and
normalises the Czech note names (``Es``, ``As``, ``H``, ``B``) so the existing
transpose logic keeps working.
"""

import re

from app.services.import_errors import SongImportError
from app.services.music_theory import Chord, SongModel
from bs4 import BeautifulSoup

BLOCKED = (
    "pisnicky-akordy.cz blocks automatic import: its song pages need a browser "
    "check first. Open the song in your browser, copy the text, and paste it "
    "into a new song or Bulk import."
)
NO_TEXT = "No song text found on that pisnicky-akordy.cz page."
UNREADABLE = "Could not read the song text on that pisnicky-akordy.cz page."

# Czech/German note names used by the site.
_NOTE_ALIASES = {
    "Es": "Eb",
    "As": "Ab",
    "Des": "Db",
    "Ges": "Gb",
    "Ces": "H",
    "Fes": "E",
    "Fis": "F#",
    "Cis": "C#",
    "Gis": "G#",
    "Dis": "D#",
    "Ais": "A#",
    "His": "C",
}
_ROOT = re.compile(r"^([A-H])([#b]?)(.*)$")
_TOKEN = re.compile(r"\S+")
_CHORD_LINE_LEFTOVER = re.compile(r"[\s|:,;.\-–—()\[\]*xX0-9]*")
_REPEAT_MARK = re.compile(r"(?:x\d+|\d+x)", re.IGNORECASE)
# Chord suffixes the song model understands. Rejecting arbitrary words here
# keeps a lyric such as "Ahoj" from being read as an A chord with a "hoj"
# quality.
_QUALITY_WORDS = (
    "maj",
    "min",
    "dim",
    "aug",
    "sus",
    "add",
    "dom",
    "mi",
    "no",
    "m",
)
_QUALITY_CHARS = set("#b0123456789/()+-°ø")


def _valid_quality(suffix: str) -> bool:
    """True for a chord-quality suffix such as ``m7b5`` or ``sus4``."""
    lowered = suffix.lower()
    index = 0
    while index < len(lowered):
        if lowered[index] in _QUALITY_CHARS:
            index += 1
            continue
        for word in _QUALITY_WORDS:
            if lowered.startswith(word, index):
                index += len(word)
                break
        else:
            return False
    return True


def _normalise_root(note: str) -> str:
    """Normalise a bare note name used by the site."""
    note = _NOTE_ALIASES.get(note, note)
    if note == "Cb":
        return "B"
    if note == "Fb":
        return "E"
    if note == "B#":
        return "C"
    if note.startswith("H"):
        # H is B natural in Czech notation.
        return "B" + note[1:]
    if note == "B":
        # B is B flat in Czech notation.
        return "Bb"
    return note


def _normalise_suffix(suffix: str) -> str:
    if suffix.startswith("min") and (len(suffix) == 3 or suffix[3:4].isdigit()):
        return "m" + suffix[3:]
    if suffix.startswith("mi") and (len(suffix) == 2 or suffix[2:3].isdigit()):
        return "m" + suffix[2:]
    return suffix


def _replace_alias(token: str) -> str:
    for alias, standard in _NOTE_ALIASES.items():
        if not token.startswith(alias):
            continue
        remainder = token[len(alias) :]
        if alias.endswith("s") and remainder.startswith("u"):
            if alias in ("As", "Es"):
                # "Asus4"/"Esus4" are A/E sus chords, not A-flat/E-flat.
                continue
            # "Aisus4"/"Fisus4": the alias's final "s" is the start of "sus4".
            return standard + "s" + remainder
        return standard + remainder
    return token


def normalise_chord(token: str) -> str | None:
    """Return a standard chord name, or None when the token is not a chord."""
    token = token.strip().strip(",|:;()[]{}-")
    if not token or _REPEAT_MARK.fullmatch(token):
        return None
    bass = None
    if "/" in token:
        token, slash, bass_part = token.rpartition("/")
        if not token or not slash:
            return None
        bass = _normalise_root(bass_part)
    token = _replace_alias(token)
    match = _ROOT.match(token)
    if match is None:
        return None
    root, accidental, suffix = match.groups()
    suffix = _normalise_suffix(suffix)
    if not _valid_quality(suffix):
        return None
    note = _normalise_root(f"{root}{accidental}")
    name = f"{note}{suffix}"
    if bass:
        name = f"{name}/{bass}"
    try:
        Chord.parse(name)
    except (KeyError, IndexError, ValueError):
        return None
    return name


def _chord_positions(line: str) -> list[tuple[int, str]]:
    line = line.expandtabs()
    positions = []
    for match in _TOKEN.finditer(line):
        name = normalise_chord(match.group())
        if name is not None:
            positions.append((match.start(), name))
    return positions


def _is_chord_line(line: str) -> bool:
    line = line.expandtabs()
    positions = _chord_positions(line)
    if not positions:
        return False
    remainder = list(line)
    for match in _TOKEN.finditer(line):
        if normalise_chord(match.group()) is not None:
            remainder[match.start() : match.end()] = " " * len(match.group())
    return bool(_CHORD_LINE_LEFTOVER.fullmatch("".join(remainder)))


def _is_chord_list(line: str) -> bool:
    tokens = line.split()
    return (
        len(tokens) >= 2
        and all(token.endswith(",") for token in tokens)
        and all(normalise_chord(token) is not None for token in tokens)
    )


def _is_lyric(line: str) -> bool:
    return bool(line.strip()) and not _is_chord_line(line)


def _plain(text: str) -> str:
    """Keep literal source brackets from being read as ChordPro chords."""
    return text.replace("[", "(").replace("]", ")")


def _merge_chord_line(chords: str, lyrics: str) -> str:
    merged = _plain(lyrics.expandtabs())
    for column, name in reversed(_chord_positions(chords)):
        if column > len(merged):
            merged = merged.ljust(column)
        merged = f"{merged[:column]}[{name}]{merged[column:]}"
    return merged.rstrip()


def _chord_only_line(chords: str) -> str:
    return " ".join(f"[{name}]" for _, name in _chord_positions(chords))


def parse_song_text(text: str) -> str:
    """Turn a chord-over-lyrics ``pre`` block into inline ChordPro."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    # The first line is often a comma-separated list of the chords used.
    while lines and _is_chord_list(lines[0]):
        lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)

    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if _is_chord_line(line):
            following = lines[index + 1] if index + 1 < len(lines) else ""
            if _is_lyric(following):
                out.append(_merge_chord_line(line, following))
                index += 2
                continue
            out.append(_chord_only_line(line))
            index += 1
            continue
        out.append(_plain(line.rstrip()))
        index += 1
    return "\n".join(out).strip("\n")


def _is_challenge(soup: BeautifulSoup) -> bool:
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    return (
        "Just a moment" in title
        or "Attention Required" in title
        or soup.select_one("#challenge-form") is not None
        or soup.select_one('script[src*="challenge-platform"]') is not None
    )


def _title_and_artist(soup: BeautifulSoup) -> tuple[str, str]:
    header = soup.select_one("#songheader") or soup.select_one(".songheader")
    title = artist = ""
    if header is not None:
        h1 = header.find("h1")
        h2 = header.find("h2")
        if h1 is not None:
            title = h1.get_text(" ", strip=True)
        if h2 is not None:
            artist = h2.get_text(" ", strip=True)
    if not title and soup.title is not None:
        page_title = re.sub(
            r"\s*-\s*akordy a text písně?\s*$",
            "",
            soup.title.get_text(" ", strip=True),
            flags=re.IGNORECASE,
        )
        if " - " in page_title:
            artist_part, title_part = page_title.split(" - ", 1)
            artist = artist or artist_part.strip()
            title = title_part.strip()
    return title or "Unknown", artist or "Unknown"


def parse_pisnicky_html(html: str) -> SongModel:
    soup = BeautifulSoup(html, "lxml")
    if _is_challenge(soup):
        raise SongImportError(BLOCKED)
    pre = soup.select_one("#songtext pre") or soup.select_one("pre")
    if pre is None:
        raise SongImportError(NO_TEXT)
    body = parse_song_text(pre.get_text())
    if not body.strip():
        raise SongImportError(NO_TEXT)
    title, artist = _title_and_artist(soup)
    try:
        song = SongModel.from_chordpro(body)
    except (KeyError, IndexError, ValueError) as error:
        raise SongImportError(UNREADABLE) from error
    return song.model_copy(update={"title": title, "artist": artist})
