import logging
from urllib.parse import urljoin, urlparse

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
MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 4
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _loggable(value: str) -> str:
    """Escape control characters before a user-supplied value reaches a log."""
    return value.encode("unicode_escape", "backslashreplace").decode("ascii", "replace")


def _host_allowed(host: str | None, allowed: tuple[str, ...]) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == domain or host.endswith(f".{domain}") for domain in allowed)


def _is_challenge_response(response: requests.Response | None) -> bool:
    return (
        response is not None
        and response.headers.get("cf-mitigated", "").lower() == "challenge"
    )


def fetch_url(url: str, allowed_hosts: tuple[str, ...] = ()) -> str:
    """Fetch a page without following redirects off the allowed public hosts."""
    parsed = urlparse(url)
    allowed = tuple(
        host.lower().rstrip(".")
        for host in (allowed_hosts or (parsed.hostname or "",))
        if host
    )
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        parsed = urlparse(current)
        if parsed.scheme not in ("http", "https") or not _host_allowed(
            parsed.hostname, allowed
        ):
            msg = "That URL points to an unsupported host."
            raise SongImportError(msg)
        with requests.get(
            current, timeout=30, stream=True, allow_redirects=False
        ) as resp:
            if resp.status_code in _REDIRECT_STATUSES:
                location = resp.headers.get("location")
                if not location:
                    msg = "That URL redirected without a destination."
                    raise SongImportError(msg)
                current = urljoin(current, location)
                continue
            resp.raise_for_status()
            chunks = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                total += len(chunk)
                if total > MAX_PAGE_BYTES:
                    msg = "That page is too large to import."
                    raise SongImportError(msg)
                chunks.append(chunk)
            encoding = resp.encoding or "utf-8"
            return b"".join(chunks).decode(encoding, errors="replace")
    msg = "That URL redirected too many times."
    raise SongImportError(msg)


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
        msg = "No song text found on that supermusic page."
        raise SongImportError(msg)
    try:
        return SongModel.from_chordpro(body_el.get_text(strip=True))
    except (KeyError, IndexError, ValueError) as e:
        # Bracketed text that is not a chord, such as "[R:]" or "[x]".
        msg = "Could not read the song text on that supermusic page."
        raise SongImportError(msg) from e


def scrape_supermusic(url: str) -> SongModel:
    try:
        html = fetch_url(url, ("supermusic.cz", "supermusic.sk"))
    except requests.HTTPError as e:
        logger.error(  # noqa: TRY400  a traceback would log the URL unescaped
            "Supermusic refused %s: %s", _loggable(url), _loggable(str(e))
        )
        if e.response is not None and e.response.status_code in BLOCKED_STATUSES:
            raise SongImportError(SUPERMUSIC_BLOCKED) from e
        msg = "Could not download that supermusic page."
        raise SongImportError(msg) from e
    except requests.RequestException as e:
        logger.error(  # noqa: TRY400  a traceback would log the URL unescaped
            "Failed to fetch supermusic URL: %s: %s", _loggable(url), _loggable(str(e))
        )
        msg = "Could not download that supermusic page."
        raise SongImportError(msg) from e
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
        html = fetch_url(url, ("pisnicky-akordy.cz",))
    except requests.HTTPError as e:
        logger.error(  # noqa: TRY400  a traceback would log the URL unescaped
            "pisnicky-akordy.cz refused %s: %s", _loggable(url), _loggable(str(e))
        )
        if _is_challenge_response(e.response):
            raise SongImportError(pisnicky.BLOCKED) from e
        msg = "Could not download that pisnicky-akordy.cz page."
        raise SongImportError(msg) from e
    except requests.RequestException as e:
        logger.error(  # noqa: TRY400  a traceback would log the URL unescaped
            "Failed to fetch pisnicky-akordy.cz URL: %s: %s",
            _loggable(url),
            _loggable(str(e)),
        )
        msg = "Could not download that pisnicky-akordy.cz page."
        raise SongImportError(msg) from e
    try:
        return parse_pisnicky_html(html)
    except SongImportError as e:
        if str(e) != pisnicky.BLOCKED:
            logger.warning(
                "pisnicky-akordy.cz parse failed for %s: %s",
                _loggable(url),
                _loggable(str(e)),
            )
        raise


def is_pisnicky_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "pisnicky-akordy.cz" or host.endswith(".pisnicky-akordy.cz")


def detect_source(url: str) -> str:
    if ultimate_guitar.is_ultimate_guitar_url(url):
        return "ultimate-guitar"
    if is_supermusic_url(url):
        return "supermusic"
    if is_pisnicky_url(url):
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
        logger.warning("Unsupported URL: %s", _loggable(url))
        msg = (
            "Unsupported site: import works for Ultimate Guitar, supermusic "
            "and pisnicky-akordy.cz URLs."
        )
        raise SongImportError(msg)
    if not has_lyrics(song):
        msg = "No song text found at that URL."
        raise SongImportError(msg)
    return song
