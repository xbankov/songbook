import logging
from urllib.parse import urlparse

import requests
from app.services import pisnicky, ultimate_guitar
from app.services.import_errors import SongImportError
from app.services.music_theory import SongModel
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

SUPERMUSIC_BLOCKED = (
    "Supermusic blocks automatic import: its song pages need a browser check "
    "first. Open the song in your browser, copy the text, and paste it into a "
    "new song or Bulk import."
)


# Statuses an anti-bot layer answers with instead of the page.
BLOCKED_STATUSES = {403, 429, 503}


def fetch_url(url: str) -> str:
    with requests.get(url, timeout=30) as resp:
        resp.raise_for_status()
        return resp.text


def is_supermusic_challenge(soup: BeautifulSoup) -> bool:
    """True for supermusic's anti-bot stub ("Načítavam...") instead of a song (#133)."""
    if soup.select_one('script[src*="/js/smc.js"]'):
        return True
    return soup.select_one("#msg[data-n][data-t]") is not None


def has_lyrics(song: SongModel) -> bool:
    return any(str(line).strip() for section in song.sections for line in section.lines)


def scrape_ultimate_guitar(url: str) -> SongModel:
    try:
        return ultimate_guitar.import_tab(url)
    except ultimate_guitar.UltimateGuitarError as e:
        raise SongImportError(str(e)) from e


def parse_supermusic_html(html: str) -> SongModel:
    soup = BeautifulSoup(html, "lxml")
    body_el = soup.select_one(".chord-text, pre, .chord")
    if body_el is None:
        if is_supermusic_challenge(soup):
            raise SongImportError(SUPERMUSIC_BLOCKED)
        raise SongImportError("No song text found on that supermusic page.")
    try:
        return SongModel.from_chordpro(body_el.get_text(strip=True))
    except (KeyError, IndexError, ValueError) as e:
        # Bracketed text that is not a chord, such as "[R:]" or "[x]".
        raise SongImportError(
            "Could not read the song text on that supermusic page."
        ) from e


def scrape_supermusic(url: str) -> SongModel:
    try:
        html = fetch_url(url)
    except requests.HTTPError as e:
        logger.error(f"Supermusic refused {url}: {e}")
        if e.response is not None and e.response.status_code in BLOCKED_STATUSES:
            raise SongImportError(SUPERMUSIC_BLOCKED) from e
        raise SongImportError("Could not download that supermusic page.") from e
    except requests.RequestException as e:
        logger.error(f"Failed to fetch supermusic URL: {url}: {e}")
        raise SongImportError("Could not download that supermusic page.") from e
    return parse_supermusic_html(html)


def is_supermusic_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(
        host == domain or host.endswith(f".{domain}")
        for domain in ("supermusic.cz", "supermusic.sk")
    )


def parse_pisnicky_html(html: str) -> SongModel:
    return pisnicky.parse_pisnicky_html(html)


def scrape_pisnicky(url: str) -> SongModel:
    try:
        html = fetch_url(url)
    except requests.HTTPError as e:
        logger.error(f"pisnicky-akordy.cz refused {url}: {e}")
        if e.response is not None and e.response.status_code in BLOCKED_STATUSES:
            raise SongImportError(pisnicky.BLOCKED) from e
        raise SongImportError("Could not download that pisnicky-akordy.cz page.") from e
    except requests.RequestException as e:
        logger.error(f"Failed to fetch pisnicky-akordy.cz URL: {url}: {e}")
        raise SongImportError("Could not download that pisnicky-akordy.cz page.") from e
    return parse_pisnicky_html(html)


def is_pisnicky_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "pisnicky-akordy.cz" or host.endswith(".pisnicky-akordy.cz")


def detect_source(url: str) -> str:
    if ultimate_guitar.is_ultimate_guitar_url(url):
        return "ultimate-guitar"
    elif is_supermusic_url(url):
        return "supermusic"
    elif is_pisnicky_url(url):
        return "pisnicky-akordy"
    return "unknown"


def import_from_url(url: str) -> SongModel:
    """Fetch and parse a song; raise SongImportError rather than return an empty song."""
    source = detect_source(url)
    if source == "ultimate-guitar":
        song = scrape_ultimate_guitar(url)
    elif source == "supermusic":
        song = scrape_supermusic(url)
    elif source == "pisnicky-akordy":
        song = scrape_pisnicky(url)
    else:
        logger.warning(f"Unsupported URL: {url}")
        raise SongImportError(
            "Unsupported site: import works for Ultimate Guitar, supermusic "
            "and pisnicky-akordy.cz URLs."
        )
    if not has_lyrics(song):
        raise SongImportError("No song text found at that URL.")
    return song
