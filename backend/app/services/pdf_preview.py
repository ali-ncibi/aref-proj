"""Render one PDF page as a PNG and mark the cited passage on it."""

from __future__ import annotations

import base64
import io
import re
from collections.abc import Callable
from typing import Any, Protocol, cast

from app.core.config import settings
from app.ingestion.formats import is_pdf as is_pdf


class PageMissing(Exception):
    """The requested page number is outside the document."""


class _TextPage(Protocol):
    """The pypdfium2 text page methods used here; the library ships no type stubs."""

    def get_text_range(self) -> str: ...

    def get_charbox(self, index: int, loose: bool = False) -> tuple[float, float, float, float]: ...


def _normal(text: str) -> tuple[str, list[int]]:
    """Lowercase text with single spaces, and the source index of each character.

    PDF extraction breaks lines and spaces differently from the stored chunk.
    A normalized page plus a map back to source offsets lets one search find
    the passage, whatever the line wrapping was.
    """
    out: list[str] = []
    source: list[int] = []
    pending_space = False
    for index, char in enumerate(text):
        if char.isspace():
            pending_space = True
            continue
        if pending_space and out:
            out.append(" ")
            source.append(index)
        out.append(char.lower())
        source.append(index)
        pending_space = False
    return "".join(out), source


def _word_span(page: str, snippet: str) -> tuple[int, int] | None:
    """Box the page area that holds the long words of the passage.

    A parser can read a page in a different order than the PDF text layer, for
    example a section title before the name at the top. Exact search fails then,
    but the long words of the passage still mark the right area of the page.
    """
    words = re.findall(r"[a-z0-9]{6,}", snippet.lower())[:12]
    hits = [(page.find(word), word) for word in words]
    found = [(position, word) for position, word in hits if position >= 0]
    if len(found) < 3:
        return None
    start = min(position for position, _ in found)
    end_position, end_word = max(found, key=lambda hit: hit[0])
    return start, min(end_position + len(end_word), len(page))


def _locate(text: str, snippet: str) -> tuple[int, int] | None:
    """Find the start and end offset of the passage in the page text."""
    page, source = _normal(text)
    wanted, _ = _normal(snippet)
    if not page or not wanted:
        return None
    # A long passage can be cut by a page break or a table; try shorter prefixes.
    longest = min(len(wanted), 320)
    for size in range(longest, 19, -20):
        probe = wanted[:size].strip()
        start = page.find(probe)
        if start == -1:
            continue
        last = min(start + len(probe) - 1, len(source) - 1)
        return source[start], source[last] + 1
    span = _word_span(page, wanted)
    if span is None:
        return None
    return source[span[0]], source[span[1] - 1] + 1


def _boxes(
    text: str,
    start: int,
    end: int,
    charbox: Callable[[int], tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Boxes of the characters in the range, merged into one bar per text line."""
    rows: list[list[tuple[float, float, float, float]]] = []
    for index in range(start, end):
        if text[index].isspace():
            continue
        left, bottom, right, top = charbox(index)
        if right - left <= 0 or top - bottom <= 0:
            continue
        box = (left, bottom, right, top)
        for row in rows:
            _, row_bottom, _, row_top = row[0]
            overlap = min(top, row_top) - max(bottom, row_bottom)
            if overlap > 0.5 * min(top - bottom, row_top - row_bottom):
                row.append(box)
                break
        else:
            rows.append([box])

    merged: list[tuple[float, float, float, float]] = []
    for row in rows:
        row.sort(key=lambda item: item[0])
        current = row[0]
        for box in row[1:]:
            # A gap up to a word space stays in the same bar; a wider gap is a column.
            if box[0] - current[2] <= 12:
                current = (
                    current[0],
                    min(current[1], box[1]),
                    max(current[2], box[2]),
                    max(current[3], box[3]),
                )
            else:
                merged.append(current)
                current = box
        merged.append(current)
    return merged


def boxes_for_pieces(
    data: bytes,
    pieces: list[tuple[int | None, str]],
    on_piece: Callable[[int, int], None] | None = None,
) -> list[list[dict]]:
    """Find the boxes of every chunk once, at ingestion. Blocking: call in a thread.

    A failed lookup only loses the highlight of that chunk, so the caller can
    keep the boxes it gets. ``on_piece(done, total)`` runs after each passage.
    """
    import pypdfium2 as pdfium

    found: list[list[dict]] = []
    pdf = pdfium.PdfDocument(data)
    try:
        cache: dict[int, tuple[str, float, _TextPage]] = {}
        for index, (page, text) in enumerate(pieces, start=1):
            if page is None or page < 1 or page > len(pdf):
                found.append([])
                continue
            if page not in cache:
                pdf_page = pdf[page - 1]
                width, height = pdf_page.get_size()
                text_page = pdf_page.get_textpage()
                cache[page] = (text_page.get_text_range(), height, text_page)
            page_text, height, text_page = cache[page]
            span = _locate(page_text, text) if page_text else None
            boxes = _boxes(page_text, *span, text_page.get_charbox) if span else []
            found.append(
                [
                    {"x": left, "y": height - top, "width": right - left, "height": top - bottom}
                    for left, bottom, right, top in boxes
                ]
            )
            if on_piece is not None:
                on_piece(index, len(pieces))
    finally:
        pdf.close()
    return found


def render_page(data: bytes, page: int, snippet: str = "", scale: float = 2.0) -> dict:
    """Return page size, a PNG data URL and the highlight boxes of the passage.

    Boxes use page points with the origin at the top left, so the browser can
    place them with percentages on the rendered image.
    """
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        count = len(pdf)
        if page < 1 or page > count:
            raise PageMissing(f"The document has {count} pages.")
        pdf_page = pdf[page - 1]
        width, height = pdf_page.get_size()
        text_page = pdf_page.get_textpage()
        try:
            text = text_page.get_text_range()
            found = _locate(text, snippet)
            boxes = _boxes(text, *found, text_page.get_charbox) if found else []
        finally:
            text_page.close()
        # pypdfium2 ships no type stubs, so the checker misreads render()'s
        # scale as int; the library accepts a float factor at runtime.
        image = cast(Callable[..., Any], pdf_page.render)(scale=scale).to_pil()
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)
    finally:
        pdf.close()

    highlights = [
        {"x": left, "y": height - top, "width": right - left, "height": top - bottom}
        for left, bottom, right, top in boxes
    ]
    encoded = base64.b64encode(buffer.getvalue()).decode()
    return {
        "page": page,
        "page_count": count,
        "width": width,
        "height": height,
        # A scanned page has no text, so no passage can be marked on it.
        "has_text": bool(text.strip()),
        "image": f"data:image/png;base64,{encoded}",
        "highlights": highlights,
    }


def snippet_for(text: str, limit: int = settings.preview_snippet_chars) -> str:
    """The start of a chunk, cleaned so the page search can find it."""
    return re.sub(r"\s+", " ", text).strip()[:limit]
