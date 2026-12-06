import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

TEMPLATE_DIR = Path(__file__).parent.parent / "templates"


def _page_rule(html: str) -> str:
    match = re.search(r"@page\s*\{(.*?)\n  \}", html, re.S)
    assert match is not None
    return match.group(1)


def render_songbook(songs: list[dict]) -> str:
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))
    return env.get_template("songbook_pdf.html").render(
        songbook_title="Book",
        songbook_description="",
        songs=songs,
        font="DejaVu Sans Mono",
        font_size=9,
        display_mode="above",
    )


def test_songbook_pdf_has_a_toc_and_per_song_columns():
    html = render_songbook(
        [
            {
                "title": "First",
                "artist": "Artist",
                "meta": "",
                "sections": [],
                "double_column": True,
            },
            {
                "title": "Second",
                "artist": "Artist",
                "meta": "",
                "sections": [],
                "double_column": False,
            },
        ]
    )
    assert "Contents" in html
    assert 'href="#song-1"' in html
    assert 'href="#song-2"' in html
    assert 'id="song-1"' in html
    assert "song-body double-column" in html
    assert "target-counter" in html
    page = _page_rule(html)
    assert "margin: 15mm 15mm" in page
    assert "counter(page)" in page
    assert "counter(pages)" in page
    assert "text-transform: uppercase" in html


def test_song_pdf_has_the_new_page_layout():
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))
    html = env.get_template("song_pdf.html").render(
        title="Song",
        artist="Artist",
        meta="",
        sections=[],
        double_column=False,
        font="DejaVu Sans Mono",
        font_size=9,
        display_mode="above",
    )
    page = _page_rule(html)
    assert "margin: 15mm 15mm" in page
    assert "counter(page)" in page
    assert "counter(pages)" in page
    assert "text-transform: uppercase" in html


class _CapturingHtml:
    """Stands in for WeasyPrint's HTML class and keeps the rendered markup."""

    rendered: list[str] = []

    def __init__(self, string: str):
        self.rendered.append(string)

    def write_pdf(self) -> bytes:
        return b"%PDF-1.4"


def _songbook_html(monkeypatch, per_song: list[dict]) -> str:
    from types import SimpleNamespace

    from app.services import pdf
    from app.services.music_theory import SongModel

    _CapturingHtml.rendered = []
    monkeypatch.setattr(pdf, "_load_weasyprint_html", lambda: _CapturingHtml)
    song = SongModel.from_chordpro("{title: Song}\n{artist: A}\n[A]Hello [E]world")
    song = song.model_copy(update={"key": "A"})
    settings = SimpleNamespace(
        double_column=0, transpose=0, font="DejaVu Sans Mono", font_size=10
    )
    pdf.generate_songbook_pdf([song], settings=settings, per_song=per_song)
    return _CapturingHtml.rendered[0]


def test_songbook_pdf_shows_shapes_for_the_entry_capo(monkeypatch):
    html = _songbook_html(monkeypatch, [{"capo": 2}])

    assert "Capo: 2" in html
    # The concert key stays visible next to the capo.
    assert "Key: A" in html
    assert re.search(r"\bG\b", html)
    assert re.search(r"\bD\b", html)
    assert not re.search(r"\bE\b", html)


def test_songbook_pdf_without_entry_capo_keeps_the_song_shapes(monkeypatch):
    html = _songbook_html(monkeypatch, [{"capo": None}])

    assert "Capo:" not in html
    assert re.search(r"\bE\b", html)
