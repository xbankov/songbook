"""Booklet imposition of a rendered songbook PDF."""

import io

import pytest
from fpdf import FPDF
from pypdf import PdfReader

from app.services.booklet import booklet_page_order, impose_booklet

# A4 landscape in PDF points.
A4_LANDSCAPE = (841.89, 595.28)


def _labelled_pdf(page_count: int) -> bytes:
    """An A5 PDF whose pages say "Page 1", "Page 2", ... at their left edge."""
    pdf = FPDF(format=(148, 210))
    pdf.set_font("helvetica", size=12)
    for number in range(1, page_count + 1):
        pdf.add_page()
        pdf.text(20, 20, f"Page {number}")
    return bytes(pdf.output())


def _halves(page) -> tuple[str, str]:
    """The labels on the left and the right half of a sheet side."""
    middle = float(page.mediabox.width) / 2
    left: list[str] = []
    right: list[str] = []

    def visit(text, cm, tm, font_dict, font_size):
        if not text.strip():
            return
        x = cm[0] * tm[4] + cm[2] * tm[5] + cm[4]
        (left if x < middle else right).append(text.strip())

    page.extract_text(visitor_text=visit)
    return " ".join(left), " ".join(right)


def test_page_order_pads_ten_pages_to_three_sheets():
    # Indices 10 and 11 are the blank pages that fill the last sheet.
    assert booklet_page_order(10) == [
        (11, 0),
        (1, 10),
        (9, 2),
        (3, 8),
        (7, 4),
        (5, 6),
    ]


@pytest.mark.parametrize(("page_count", "sides"), [(1, 2), (4, 2), (5, 4), (8, 4)])
def test_page_order_fills_whole_sheets(page_count, sides):
    order = booklet_page_order(page_count)

    assert len(order) == sides
    pages = sorted(index for side in order for index in side)
    assert pages == list(range(sides * 2))


def test_page_order_needs_a_page():
    with pytest.raises(ValueError, match="at least one page"):
        booklet_page_order(0)


def test_ten_a5_pages_give_three_a4_sheets_in_booklet_order():
    booklet = PdfReader(io.BytesIO(impose_booklet(_labelled_pdf(10), A4_LANDSCAPE)))

    # Three sheets printed on both sides.
    assert len(booklet.pages) == 6
    for page in booklet.pages:
        assert float(page.mediabox.width) == pytest.approx(A4_LANDSCAPE[0])
        assert float(page.mediabox.height) == pytest.approx(A4_LANDSCAPE[1])
    assert [_halves(page) for page in booklet.pages] == [
        ("", "Page 1"),
        ("Page 2", ""),
        ("Page 10", "Page 3"),
        ("Page 4", "Page 9"),
        ("Page 8", "Page 5"),
        ("Page 6", "Page 7"),
    ]


def test_pages_touch_the_fold_and_are_centred_on_the_sheet():
    # Two 100 x 50 pt pages on a 300 x 100 pt sheet.
    pdf = FPDF(unit="pt", format=(100, 50))
    pdf.set_font("helvetica", size=8)
    for number in (1, 2):
        pdf.add_page()
        pdf.text(1, 10, f"Page {number}")
    booklet = PdfReader(io.BytesIO(impose_booklet(bytes(pdf.output()), (300, 100))))
    positions: list[tuple[str, float, float]] = []

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip():
            positions.append((text.strip(), cm[4] + tm[4], cm[5] + tm[5]))

    booklet.pages[1].extract_text(visitor_text=visit)

    # Page 2 is on the left of the inner side and ends at the fold (150 pt).
    # fpdf puts the text 1 pt from the page's left edge and 10 pt from its
    # top; the page starts 25 pt above the bottom of the sheet.
    assert positions == [("Page 2", pytest.approx(51), pytest.approx(65))]
