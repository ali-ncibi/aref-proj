from __future__ import annotations

import io
import re
from collections.abc import Callable
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.core.config import settings

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".yaml", ".yml"}
HTML_SUFFIXES = {".html", ".htm"}


class UnsupportedFile(Exception):
    pass


def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    raw = re.sub(r"&nbsp;", " ", raw)
    raw = re.sub(r"&amp;", "&", raw)
    return re.sub(r"[ \t]+", " ", raw)


def parse(
    filename: str,
    data: bytes,
    on_window: Callable[[int, int, int], None] | None = None,
) -> list[tuple[int | None, str]]:
    """Return (page, text) pairs. Blocking: call it in a thread.

    ``on_window(first, last, total)`` reports the pages read in a PDF pass.
    """
    suffix = Path(filename).suffix.lower()

    if suffix == ".pdf":
        if settings.ingest_parser.strip().lower() == "docling":
            from app.ingestion import docling_parser

            return docling_parser.parse_pdf(data, on_window=on_window)

        reader = PdfReader(io.BytesIO(data))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append((index, text))
        if not pages:
            raise UnsupportedFile("The PDF has no extractable text; OCR is not enabled.")
        return pages

    if suffix == ".docx":
        doc = DocxDocument(io.BytesIO(data))
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        if not text:
            raise UnsupportedFile("The document has no text.")
        return [(None, text)]

    if suffix in HTML_SUFFIXES:
        return [(None, _html_to_text(data.decode("utf-8", errors="ignore")))]

    if suffix in TEXT_SUFFIXES or not suffix:
        return [(None, data.decode("utf-8", errors="ignore"))]

    raise UnsupportedFile(f"Unsupported file type '{suffix}'.")
