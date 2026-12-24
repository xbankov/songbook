import io
import re
from pathlib import Path

import pytest
from app.schemas.songbook import SongbookPrintSettings
from app.services.cover_image import cover_image_data_uri
from jinja2 import Environment, FileSystemLoader
from PIL import Image

TEMPLATE_DIR = Path(__file__).parent.parent / "templates"


def _page_rule(html: str) -> str:
    match = re.search(r"@page\s*\{(.*?)\n  \}", html, re.DOTALL)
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
        page_size="A4",
        margin_mm=15,
        chord_weight="bold",
        chord_color="#2c5282",
        page_numbers=True,
        cover_page=True,
        table_of_contents=True,
        page_breaks="new_page",
        section_labels="underlined",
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


def _songbook_html(
    monkeypatch,
    per_song: list[dict],
    print_settings: SongbookPrintSettings | None = None,
    **cover: str | list[tuple[str, str]],
) -> str:
    """The HTML of a songbook; ``cover`` sets fields of its SongbookCover."""
    from types import SimpleNamespace

    from app.services import pdf
    from app.services.music_theory import SongModel

    _CapturingHtml.rendered = []
    monkeypatch.setattr(pdf, "_load_weasyprint_html", lambda: _CapturingHtml)
    song = SongModel.from_chordpro(
        "{title: Song}\n{artist: A}\n{start_of_chorus}\n[A]Hello [E]world\n"
        "{end_of_chorus}"
    )
    song = song.model_copy(update={"key": "A"})
    settings = SimpleNamespace(
        double_column=0, transpose=0, font="DejaVu Sans Mono", font_size=10
    )
    pdf.generate_songbook_pdf(
        [song] * len(per_song),
        settings,
        pdf.SongbookCover(**({"title": "Songbook"} | cover)),
        per_song=per_song,
        print_settings=print_settings,
    )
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


def test_songbook_pdf_without_print_settings_keeps_the_old_layout(monkeypatch):
    html = _songbook_html(monkeypatch, [{}])

    page = _page_rule(html)
    assert "size: A4;" in page
    assert "margin: 15mm 15mm;" in page
    # The global font size still applies.
    assert "font-size: 10pt;" in html
    assert "font-weight: bold; color: #2c5282;" in html
    assert "counter(page)" in html
    assert '<div class="songbook-cover">' in html
    assert '<div class="toc">' in html
    assert ".song-entry { page-break-before: always; }" in html
    assert "border-bottom: 1px solid #e0d0b0;" in html
    assert '<div class="section-label">Chorus</div>' in html


def test_songbook_pdf_uses_the_songbook_print_settings(monkeypatch):
    settings = SongbookPrintSettings(
        paper_size="A5",
        orientation="landscape",
        margin_mm=10,
        font_size=14,
        chord_weight="normal",
        chord_color="#aa0000",
    )

    html = _songbook_html(monkeypatch, [{}], print_settings=settings)

    page = _page_rule(html)
    assert "size: A5 landscape;" in page
    assert "margin: 10mm 10mm;" in page
    assert "font-size: 14pt;" in html
    assert "font-weight: normal; color: #aa0000;" in html
    assert "#2c5282" not in html


def test_songbook_pdf_fills_unset_print_settings_from_the_defaults(monkeypatch):
    html = _songbook_html(
        monkeypatch, [{}], print_settings=SongbookPrintSettings(paper_size="Letter")
    )

    page = _page_rule(html)
    assert "size: Letter;" in page
    assert "margin: 15mm 15mm;" in page
    assert "font-size: 10pt;" in html


def test_songbook_print_settings_change_the_rendered_page_size(monkeypatch):
    from app.services import pdf

    html_class = pdf._load_weasyprint_html()
    if html_class is None:
        pytest.skip("WeasyPrint cannot load on this machine")
    default = _songbook_html(monkeypatch, [{}])
    a5 = _songbook_html(
        monkeypatch,
        [{}],
        print_settings=SongbookPrintSettings(paper_size="A5", orientation="landscape"),
    )

    default_page = html_class(string=default).render().pages[0]
    a5_page = html_class(string=a5).render().pages[0]

    # WeasyPrint measures pages in CSS pixels: 96 per inch, 25.4 mm per inch.
    def mm(px: float) -> int:
        return round(px * 25.4 / 96)

    assert (mm(default_page.width), mm(default_page.height)) == (210, 297)
    assert (mm(a5_page.width), mm(a5_page.height)) == (210, 148)


def test_songbook_pdf_can_drop_page_numbers_and_contents(monkeypatch):
    settings = SongbookPrintSettings(page_numbers=False, table_of_contents=False)

    html = _songbook_html(monkeypatch, [{}], print_settings=settings)

    assert "counter(page)" not in _page_rule(html)
    assert '<div class="toc">' not in html
    assert "Contents" not in html


def test_songbook_pdf_can_leave_out_the_cover_page(monkeypatch):
    settings = SongbookPrintSettings(cover_page=False)

    html = _songbook_html(monkeypatch, [{}], print_settings=settings)

    assert '<div class="songbook-cover">' not in html
    assert '<div class="toc">' in html
    assert "Hello" in html


def test_songbook_pdf_shows_the_cover_page_when_enabled(monkeypatch):
    settings = SongbookPrintSettings(cover_page=True)

    html = _songbook_html(monkeypatch, [{}], print_settings=settings)

    assert '<div class="songbook-cover">' in html
    assert "<h1>Songbook</h1>" in html
    assert 'class="songbook-subtitle"' not in html


def test_songbook_pdf_without_a_cover_has_one_page_less(monkeypatch):
    from app.services import pdf

    html_class = pdf._load_weasyprint_html()
    if html_class is None:
        pytest.skip("WeasyPrint cannot load on this machine")
    base = {"table_of_contents": False}
    with_cover = _songbook_html(
        monkeypatch, [{}], print_settings=SongbookPrintSettings(**base)
    )
    without_cover = _songbook_html(
        monkeypatch,
        [{}],
        print_settings=SongbookPrintSettings(cover_page=False, **base),
    )

    assert len(html_class(string=with_cover).render().pages) == 2
    assert len(html_class(string=without_cover).render().pages) == 1


def test_songbook_pdf_prints_a5_pages_as_an_a4_booklet():
    from types import SimpleNamespace

    from app.services import pdf
    from app.services.music_theory import SongModel
    from pypdf import PdfReader

    if pdf._load_weasyprint_html() is None:
        pytest.skip("WeasyPrint cannot load on this machine")
    song = SongModel.from_chordpro("{title: Song}\n[A]Hello [E]world\n")
    settings = SimpleNamespace(
        double_column=0, transpose=0, font="DejaVu Sans Mono", font_size=10
    )
    print_settings = SongbookPrintSettings(paper_size="A5", booklet=True)

    # A cover, the contents and five songs on a page each: seven A5 pages.
    result = pdf.generate_songbook_pdf(
        [song] * 5,
        settings,
        pdf.SongbookCover(title="Songbook"),
        print_settings=print_settings,
    )

    pages = PdfReader(result).pages
    assert len(pages) == 4
    for page in pages:
        assert float(page.mediabox.width) == pytest.approx(297 * 72 / 25.4)
        assert float(page.mediabox.height) == pytest.approx(210 * 72 / 25.4)


def test_songs_longer_than_a_page_counts_the_pages_of_each_song():
    from types import SimpleNamespace

    from app.services import pdf

    pages = [
        SimpleNamespace(anchors={}),
        SimpleNamespace(anchors={"song-1": (0, 0), "song-2": (0, 0)}),
        SimpleNamespace(anchors={"song-2": (0, 0)}),
        SimpleNamespace(anchors={"song-3": (0, 0), "song-x": (0, 0)}),
        SimpleNamespace(anchors={"song-10": (0, 0), "chorus-2": (0, 0)}),
        SimpleNamespace(anchors={"song-10": (0, 0)}),
    ]

    assert pdf._songs_longer_than_a_page(pages) == {2, 10}


def test_songbook_pdf_marks_no_song_for_a_left_page_by_default(monkeypatch):
    html = _songbook_html(monkeypatch, [{}, {}])

    assert "start-left" not in html.split("</style>")[1]


def _song_start_pages(pdf_file: io.BytesIO, titles: list[str]) -> dict[str, int]:
    """Page number (from 1) where each title is first printed."""
    from pypdf import PdfReader

    starts: dict[str, int] = {}
    for number, page in enumerate(PdfReader(pdf_file).pages, start=1):
        text = page.extract_text()
        for title in titles:
            if title not in starts and re.search(rf"^{title}$", text, re.MULTILINE):
                starts[title] = number
    return starts


def _songbook_start_pages(
    titles: list[str], page_breaks: str, *, long_songs_start_left: bool | None
) -> dict[str, int]:
    """Render an A5 songbook and return the page where each song starts.

    Titles starting with "Long" are songs of two pages.
    """
    from types import SimpleNamespace

    from app.services import pdf
    from app.services.music_theory import SongModel

    if pdf._load_weasyprint_html() is None:
        pytest.skip("WeasyPrint cannot load on this machine")
    long_body = "".join(f"[A]Line {n} of a long song\n" for n in range(20))
    songs = [
        SongModel.from_chordpro(
            f"{{title: {title}}}\n"
            + (long_body if title.startswith("Long") else "[A]Hello\n")
        )
        for title in titles
    ]
    settings = SimpleNamespace(
        double_column=0, transpose=0, font="DejaVu Sans Mono", font_size=10
    )
    print_settings = SongbookPrintSettings(
        paper_size="A5",
        page_breaks=page_breaks,
        long_songs_start_left=long_songs_start_left,
    )
    result = pdf.generate_songbook_pdf(
        songs,
        settings,
        pdf.SongbookCover(title="Songbook"),
        print_settings=print_settings,
    )
    return _song_start_pages(result, titles)


@pytest.mark.parametrize("page_breaks", ["new_page", "keep_together"])
def test_songbook_pdf_starts_two_page_songs_on_a_left_page(page_breaks):
    titles = ["Long One", "Short One", "Short Two", "Long Two", "Short Three"]
    without = _songbook_start_pages(titles, page_breaks, long_songs_start_left=None)

    starts = _songbook_start_pages(titles, page_breaks, long_songs_start_left=True)

    # Page 1 (the cover) is a right page, so left pages have even numbers.
    assert without["Long One"] % 2 == 1
    assert without["Long Two"] % 2 == 1
    assert starts["Long One"] % 2 == 0
    assert starts["Long Two"] % 2 == 0
    assert list(starts) == titles
    assert sorted(starts.values()) == list(starts.values())


def test_songbook_pdf_adds_a_blank_page_only_before_a_right_page_start():
    titles = ["Long One", "Long Two", "Short One"]

    without = _songbook_start_pages(titles, "new_page", long_songs_start_left=None)
    with_left = _songbook_start_pages(titles, "new_page", long_songs_start_left=True)

    # Cover and contents take pages 1 and 2, so "Long One" starts on the
    # right page 3. One blank page moves it to page 4, and that also puts
    # "Long Two" on a left page.
    assert without == {"Long One": 3, "Long Two": 5, "Short One": 7}
    assert with_left == {"Long One": 4, "Long Two": 6, "Short One": 8}


def _cover_image(size: tuple[int, int]) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, "PNG")
    return cover_image_data_uri(buffer.getvalue(), "image/png")


def test_songbook_pdf_shows_the_cover_image(monkeypatch):
    image = _cover_image((4, 3))

    html = _songbook_html(monkeypatch, [{}], image=image)

    assert '<div class="songbook-cover with-image">' in html
    assert f'<img src="{image}" alt="">' in html
    # Half of A4's 297 mm less two 15 mm margins.
    assert "max-height: 133mm;" in html


@pytest.mark.parametrize(
    "paper_size, margin_mm, height_mm",
    [
        # 210 mm less two 15 mm margins and 95 mm for the text.
        ("A4", 15, 85),
        ("A5", 15, 23),
        # The text alone fills this page, so the image gets its smallest size.
        ("A5", 40, 20),
    ],
)
def test_songbook_cover_image_is_smaller_on_a_landscape_page(
    monkeypatch, paper_size, margin_mm, height_mm
):
    html = _songbook_html(
        monkeypatch,
        [{}],
        print_settings=SongbookPrintSettings(
            paper_size=paper_size, orientation="landscape", margin_mm=margin_mm
        ),
        image=_cover_image((4, 3)),
    )

    assert f"max-height: {height_mm}mm;" in html


def test_songbook_pdf_without_a_cover_page_leaves_out_the_image(monkeypatch):
    html = _songbook_html(
        monkeypatch,
        [{}],
        print_settings=SongbookPrintSettings(cover_page=False),
        image=_cover_image((4, 3)),
    )

    assert "<img" not in html


@pytest.mark.parametrize("paper_size", ["A4", "A5", "Letter"])
@pytest.mark.parametrize("orientation", ["portrait", "landscape"])
@pytest.mark.parametrize("image_size", [(3000, 300), (300, 3000)])
def test_songbook_cover_with_an_image_stays_on_one_page(
    monkeypatch, paper_size, orientation, image_size
):
    from app.services import pdf

    html_class = pdf._load_weasyprint_html()
    if html_class is None:
        pytest.skip("WeasyPrint cannot load on this machine")
    html = _songbook_html(
        monkeypatch,
        [{}],
        print_settings=SongbookPrintSettings(
            paper_size=paper_size, orientation=orientation, table_of_contents=False
        ),
        subtitle="Songs for the fire",
        description="Songs we sing around the fire every summer. " * 3,
        metadata=[
            ("Author", "Jana"),
            ("Date", "2026-07-01"),
            ("Genre", "Folk"),
            ("Difficulty", "Easy"),
        ],
        image=_cover_image(image_size),
    )

    # The cover and one song.
    assert len(html_class(string=html).render().pages) == 2


def test_songbook_pdf_keeps_songs_together_instead_of_a_page_each(monkeypatch):
    settings = SongbookPrintSettings(page_breaks="keep_together")

    html = _songbook_html(monkeypatch, [{}], print_settings=settings)

    assert ".song-entry { page-break-inside: avoid;" in html
    assert ".song-entry { page-break-before: always; }" not in html


def test_songbook_pdf_plain_section_labels_have_no_underline(monkeypatch):
    settings = SongbookPrintSettings(section_labels="plain")

    html = _songbook_html(monkeypatch, [{}], print_settings=settings)

    assert '<div class="section-label">Chorus</div>' in html
    assert "border-bottom: 1px solid #e0d0b0;" not in html
    assert "text-transform: uppercase;" not in html


def test_songbook_pdf_can_hide_section_labels(monkeypatch):
    settings = SongbookPrintSettings(section_labels="hidden")

    html = _songbook_html(monkeypatch, [{}], print_settings=settings)

    assert 'class="section-label"' not in html
    assert "Hello" in html


def test_songbook_keep_together_puts_short_songs_on_one_page(monkeypatch):
    from app.services import pdf

    html_class = pdf._load_weasyprint_html()
    if html_class is None:
        pytest.skip("WeasyPrint cannot load on this machine")
    base = {"table_of_contents": False}
    one_per_page = _songbook_html(
        monkeypatch, [{}, {}], print_settings=SongbookPrintSettings(**base)
    )
    together = _songbook_html(
        monkeypatch,
        [{}, {}],
        print_settings=SongbookPrintSettings(page_breaks="keep_together", **base),
    )

    # Cover page, then the songs.
    assert len(html_class(string=one_per_page).render().pages) == 3
    assert len(html_class(string=together).render().pages) == 2
