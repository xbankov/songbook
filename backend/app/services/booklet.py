"""Booklet imposition: two book pages side by side on each sheet side.

Printed on both sides (flipping on the short edge), stacked and folded in
the middle, the sheets read as a book in page order.
"""

import io

from pypdf import PdfReader, PdfWriter, Transformation

# Pages are added at the end so the page count fills whole sheets; one sheet
# carries four book pages.
PAGES_PER_SHEET = 4


def booklet_page_order(page_count: int) -> list[tuple[int, int]]:
    """Book page indices (from 0) for the left and right half of each sheet side.

    The list alternates front and back sides of the sheets in printing order.
    Indices at or past ``page_count`` are blank padding pages.
    """
    if page_count < 1:
        msg = "A booklet needs at least one page"
        raise ValueError(msg)
    total = -(-page_count // PAGES_PER_SHEET) * PAGES_PER_SHEET
    sides = []
    for sheet in range(total // PAGES_PER_SHEET):
        outer = 2 * sheet
        sides.append((total - 1 - outer, outer))
        sides.append((outer + 1, total - 2 - outer))
    return sides


def impose_booklet(pdf_bytes: bytes, sheet_size: tuple[float, float]) -> bytes:
    """Place the pages of a PDF two-up on each side of a sheet, in booklet order.

    ``sheet_size`` is the width and height of a sheet side in points. The
    fold runs down its middle: each page touches the fold and is centred
    from top to bottom. A page wider than half the sheet is cut at the
    sheet edge, so callers pick a sheet that fits two pages.
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages = reader.pages
    order = booklet_page_order(len(pages))
    sheet_width, sheet_height = sheet_size
    fold = sheet_width / 2
    writer = PdfWriter()
    for left, right in order:
        side = writer.add_blank_page(width=sheet_width, height=sheet_height)
        for index, is_left in ((left, True), (right, False)):
            if index >= len(pages):
                continue
            box = pages[index].mediabox
            x = fold - float(box.width) if is_left else fold
            y = (sheet_height - float(box.height)) / 2
            move = Transformation().translate(
                x - float(box.left), y - float(box.bottom)
            )
            side.merge_transformed_page(pages[index], move)
    if reader.metadata:
        writer.add_metadata(reader.metadata)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()
