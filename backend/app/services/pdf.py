import io
import logging
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from app.models.settings import Settings
from app.schemas.songbook import SongbookPrintSettings
from app.services.booklet import impose_booklet
from app.services.music_theory import Section, SongModel
from jinja2 import Environment, FileSystemLoader

if TYPE_CHECKING:
    from fpdf import FPDF

TEMPLATE_DIR = Path(__file__).parent.parent / "templates"

logger = logging.getLogger(__name__)

# Portrait page heights and widths in millimetres.
PAGE_SIZES_MM = {"A4": (297, 210), "A5": (210, 148), "Letter": (279, 216)}
DEFAULT_MARGIN_MM = 15
POINTS_PER_MM = 72 / 25.4
# Booklets print two A5 pages on each side of a landscape A4 sheet.
BOOKLET_SHEET_POINTS = (297 * POINTS_PER_MM, 210 * POINTS_PER_MM)
# Height kept free for the cover text next to an image: a one-line title and
# subtitle, a description of up to three lines and the four details.
COVER_TEXT_HEIGHT_MM = 95
# Below this a cover image is too small to be worth printing.
MIN_COVER_IMAGE_HEIGHT_MM = 20


def _build_line_data(line_parts: list) -> dict:
    text_chars = []
    chord_positions = []
    pos = 0
    for part in line_parts:
        if isinstance(part, str):
            text_chars.append(part)
            pos += len(part)
        else:
            chord_positions.append((pos, str(part)))

    text = "".join(text_chars)
    chord_line_chars = []
    inline_parts = []
    last_end = 0
    for cp in chord_positions:
        p, chord_str = cp
        while len(chord_line_chars) < p:
            chord_line_chars.append("\xa0")
        for c in chord_str:
            chord_line_chars.append(c)
        if p > last_end:
            inline_parts.append(text[last_end:p])
        inline_parts.append(f"[{chord_str}]")
        last_end = p
    if last_end < len(text):
        inline_parts.append(text[last_end:])

    chord_line = "".join(chord_line_chars) if chord_positions else ""
    inline_text = "".join(inline_parts) if chord_positions else text

    return {
        "text": text,
        "chord_line": chord_line,
        "inline": inline_text,
    }


def _build_section_data(section: Section) -> dict:
    label = section.label
    lines = [_build_line_data(line.parts) for line in section.lines]
    return {
        "label": label,
        "title": section.title,
        "lines": lines,
    }


def _build_song_data(song: SongModel) -> dict:
    meta_parts = []
    if song.capo:
        meta_parts.append(f"Capo: {song.capo}")
    if song.key:
        meta_parts.append(f"Key: {song.key}")
    if song.starting_note:
        meta_parts.append(f"Starting note: {song.starting_note}")
    if song.rhythm:
        meta_parts.append(f"Rhythm: {song.rhythm}")
    return {
        "title": song.title,
        "artist": song.artist,
        "meta": " | ".join(meta_parts),
        "sections": [_build_section_data(s) for s in song.sections],
    }


def _render_song_fpdf(pdf: "FPDF", song: SongModel, settings: Settings) -> None:
    if settings.transpose:
        song = song.transpose(settings.transpose)

    pdf.set_font("DejaVu", "B", 16)
    pdf.set_text_color(0, 0, 0)
    pdf.cell(0, 8, song.title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 11)
    pdf.set_text_color(85, 85, 85)
    pdf.cell(0, 6, song.artist, new_x="LMARGIN", new_y="NEXT")

    meta_parts = []
    if song.capo:
        meta_parts.append(f"Capo: {song.capo}")
    if song.key:
        meta_parts.append(f"Key: {song.key}")
    if song.starting_note:
        meta_parts.append(f"Starting note: {song.starting_note}")
    if song.rhythm:
        meta_parts.append(f"Rhythm: {song.rhythm}")
    if meta_parts:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_text_color(136, 136, 136)
        pdf.cell(0, 5, " | ".join(meta_parts), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)
    pdf.set_text_color(0, 0, 0)

    font_name = (
        settings.font
        if settings.font in ("DejaVuMono", "DejaVuSans", "DejaVu")
        else "DejaVuMono"
    )
    display_mode = "above"
    font_size = settings.font_size

    for section in song.sections:
        if section.label:
            label_text = (section.title or section.label.capitalize()).upper()
            pdf.set_font("DejaVu", "B", 10)
            pdf.set_text_color(139, 69, 19)
            pdf.cell(0, 6, label_text, new_x="LMARGIN", new_y="NEXT")
            pdf.set_draw_color(224, 208, 176)
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
            pdf.ln(2)

        for line in section.lines:
            if display_mode == "above":
                text_parts = []
                chord_positions: list[tuple[int, str]] = []
                position = 0
                for part in line.parts:
                    if isinstance(part, str):
                        text_parts.append(part)
                        position += len(part)
                    else:
                        chord_positions.append((position, str(part)))

                text_line = "".join(text_parts)
                if chord_positions:
                    grouped: dict[int, list[str]] = {}
                    for chord_position, chord in chord_positions:
                        grouped.setdefault(chord_position, []).append(chord)
                    width = max(
                        [len(text_line)]
                        + [
                            chord_position + len("/".join(chords))
                            for chord_position, chords in grouped.items()
                        ]
                    )
                    chord_line = [" "] * width
                    for chord_position, chords in grouped.items():
                        for offset, char in enumerate("/".join(chords)):
                            chord_line[chord_position + offset] = char
                    pdf.set_font("DejaVuMono", "B", font_size)
                    pdf.set_text_color(44, 82, 130)
                    pdf.cell(
                        0,
                        5,
                        "".join(chord_line).rstrip() or " ",
                        new_x="LMARGIN",
                        new_y="NEXT",
                    )

                pdf.set_font("DejaVuMono", "", font_size)
                pdf.set_text_color(0, 0, 0)
                pdf.cell(0, 5, text_line, new_x="LMARGIN", new_y="NEXT")
            else:
                pdf.set_font(font_name, "", font_size)
                pdf.set_text_color(0, 0, 0)
                text_parts = []
                for part in line.parts:
                    if isinstance(part, str):
                        text_parts.append(part)
                    else:
                        text_parts.append(f"[{part}]")
                pdf.cell(0, 5, "".join(text_parts), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)


class PdfRenderingUnavailable(RuntimeError):
    """WeasyPrint cannot render PDFs on this server."""


def _load_weasyprint_html() -> type | None:
    """Return WeasyPrint's ``HTML`` class, or None when it cannot be loaded.

    WeasyPrint loads Pango/GObject when it is imported, so missing system
    libraries raise OSError rather than ImportError (#207).
    """
    try:
        from weasyprint import HTML
    except (ImportError, OSError):
        logger.exception("WeasyPrint is unavailable; PDF rendering is degraded")
        return None
    return HTML


def generate_song_pdf(song: SongModel, settings: Settings) -> io.BytesIO:
    html_class = _load_weasyprint_html()
    if html_class is None:
        return _generate_song_fpdf(song, settings)
    if settings.transpose:
        song = song.transpose(settings.transpose)
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=True)
    template = env.get_template("song_pdf.html")
    data = _build_song_data(song)
    html = template.render(
        title=data["title"],
        artist=data["artist"],
        meta=data["meta"],
        sections=data["sections"],
        double_column=settings.double_column,
        font=settings.font,
        font_size=settings.font_size,
        display_mode="above",
    )
    pdf_bytes = html_class(string=html).write_pdf()
    return io.BytesIO(pdf_bytes)


def _generate_song_fpdf(song: SongModel, settings: Settings) -> io.BytesIO:
    """Plain fallback when WeasyPrint is unavailable."""
    from fpdf import FPDF

    class NumberedPDF(FPDF):
        def footer(self) -> None:
            self.set_y(-15)
            self.set_font("DejaVu", "", 8)
            self.set_text_color(102, 102, 102)
            self.cell(0, 10, f"{self.page_no()} / {{nb}}", align="C")

    pdf = NumberedPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_font(
        "DejaVu", "", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", uni=True
    )
    pdf.add_font(
        "DejaVu",
        "B",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        uni=True,
    )
    pdf.add_font(
        "DejaVuMono",
        "",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        uni=True,
    )
    pdf.add_font(
        "DejaVuMono",
        "B",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        uni=True,
    )
    pdf.add_font(
        "DejaVuSans",
        "",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        uni=True,
    )
    pdf.add_font(
        "DejaVuSans",
        "B",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        uni=True,
    )
    pdf.alias_nb_pages()
    pdf.add_page()
    _render_song_fpdf(pdf, song, settings)
    return io.BytesIO(pdf.output())


def _cover_image_height_mm(print_settings: SongbookPrintSettings) -> int:
    """Tallest cover image that leaves room for the text on the same page.

    At most half the space between the page margins, and less on a low page.
    Text longer than COVER_TEXT_HEIGHT_MM, or a low page with wide margins,
    can still continue on a second page.
    """
    height, width = PAGE_SIZES_MM[print_settings.paper_size or "A4"]
    if print_settings.orientation == "landscape":
        height = width
    space = height - 2 * (print_settings.margin_mm or DEFAULT_MARGIN_MM)
    return max(MIN_COVER_IMAGE_HEIGHT_MM, min(space // 2, space - COVER_TEXT_HEIGHT_MM))


def _songbook_layout(
    settings: Settings, print_settings: SongbookPrintSettings
) -> dict[str, str | int | bool]:
    """Template values for the page, chord and song layout.

    Values the songbook does not set fall back to the global settings or to
    the built-in layout.
    """
    page_size = print_settings.paper_size or "A4"
    if print_settings.orientation:
        page_size = f"{page_size} {print_settings.orientation}"
    return {
        "page_size": page_size,
        "margin_mm": print_settings.margin_mm or DEFAULT_MARGIN_MM,
        "font_size": print_settings.font_size or settings.font_size,
        "chord_weight": print_settings.chord_weight or "bold",
        "chord_color": print_settings.chord_color or "#2c5282",
        "page_numbers": print_settings.page_numbers is not False,
        "cover_page": print_settings.cover_page is not False,
        "cover_image_height_mm": _cover_image_height_mm(print_settings),
        "table_of_contents": print_settings.table_of_contents is not False,
        "page_breaks": print_settings.page_breaks or "new_page",
        "section_labels": print_settings.section_labels or "underlined",
    }


def _songs_longer_than_a_page(pages: list) -> set[int]:
    """Numbers (from 1) of the songs that appear on more than one page.

    WeasyPrint lists an element's id among the anchors of every page that
    holds a part of it, so counting the pages per ``song-<n>`` id gives the
    length of each song.
    """
    page_counts: Counter[int] = Counter()
    for page in pages:
        for anchor in page.anchors:
            prefix, _, number = anchor.partition("-")
            if prefix == "song" and number.isdigit():
                page_counts[int(number)] += 1
    return {number for number, count in page_counts.items() if count > 1}


def generate_songbook_pdf(
    songs: list[SongModel],
    settings: Settings,
    title: str = "Songbook",
    subtitle: str | None = None,
    description: str = "",
    per_song: list[dict] | None = None,
    metadata: list[tuple[str, str]] | None = None,
    print_settings: SongbookPrintSettings | None = None,
    cover_image: str | None = None,
) -> io.BytesIO:
    """Render a songbook PDF.

    ``metadata`` is a list of (label, value) pairs for the cover.
    ``print_settings`` is the songbook's own layout, if it has one.
    ``cover_image`` is a ``data:`` URI of the picture on the cover.
    """
    per_song = per_song or [{} for _ in songs]
    html_class = _load_weasyprint_html()
    if html_class is None:
        msg = "PDF rendering is unavailable on this server."
        raise PdfRenderingUnavailable(msg)
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=True)
    template = env.get_template("songbook_pdf.html")
    songs_data = []
    for index, song in enumerate(songs):
        options = per_song[index]
        if settings.transpose:
            song = song.transpose(settings.transpose)
        if options.get("transpose"):
            song = song.transpose(options["transpose"])
        if options.get("capo") is not None:
            song = song.with_capo(options["capo"])
        data = _build_song_data(song)
        data["double_column"] = options.get(
            "double_column", bool(settings.double_column)
        )
        songs_data.append(data)
    print_settings = print_settings or SongbookPrintSettings()

    def render_html(left_start_songs: set[int]) -> str:
        return template.render(
            songbook_title=title,
            songbook_subtitle=subtitle,
            songbook_description=description,
            songbook_metadata=metadata or [],
            cover_image=cover_image,
            songs=songs_data,
            font=settings.font,
            display_mode="above",
            left_start_songs=left_start_songs,
            **_songbook_layout(settings, print_settings),
        )

    html = render_html(set())
    if print_settings.long_songs_start_left:
        # Only a first layout shows which songs run over a page, so the
        # songbook is laid out a second time when one of them does.
        document = html_class(string=html).render()
        long_songs = _songs_longer_than_a_page(document.pages)
        if long_songs:
            document = html_class(string=render_html(long_songs)).render()
        pdf_bytes = document.write_pdf()
    else:
        pdf_bytes = html_class(string=html).write_pdf()
    if print_settings.booklet:
        pdf_bytes = impose_booklet(pdf_bytes, BOOKLET_SHEET_POINTS)
    return io.BytesIO(pdf_bytes)
