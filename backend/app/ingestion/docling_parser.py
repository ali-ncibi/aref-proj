"""Docling PDF parser: text with page numbers, CPU only, one converter per process."""

from __future__ import annotations

import io
import logging
import threading
from collections.abc import Callable
from typing import Any

from app.core.config import settings
from app.ingestion.parsers import UnsupportedFile

log = logging.getLogger(__name__)

# Docling loads ~500 MB of models. Build the converter once and run one
# conversion at a time, so a worker never holds two pipelines in memory.
_lock = threading.Lock()
_converter: Any = None

# A 150 page file does not fit in memory at once: Docling keeps every page
# image and its layout while it converts. Read the file in windows instead.
WINDOW_PAGES = max(1, settings.docling_page_window)


def _build_converter() -> Any:
    from docling.datamodel.accelerator_options import (
        AcceleratorDevice,
        AcceleratorOptions,
    )
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        PdfPipelineOptions,
        TableFormerMode,
        TableStructureOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions()
    # OCR runs only on pages without a text layer (OcrMode.DEFAULT).
    options.do_ocr = True
    options.do_table_structure = True
    options.table_structure_options = TableStructureOptions(mode=TableFormerMode.FAST)
    options.accelerator_options = AcceleratorOptions(
        num_threads=settings.docling_threads,
        device=AcceleratorDevice.CPU,
    )
    if settings.docling_document_timeout > 0:
        options.document_timeout = float(settings.docling_document_timeout)
    artifacts = settings.docling_artifacts_path.strip()
    if artifacts:
        options.artifacts_path = artifacts

    log.info("building the Docling converter")
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def _page_and_text(item: Any) -> tuple[int | None, str]:
    prov = getattr(item, "prov", None) or []
    page = getattr(prov[0], "page_no", None) if prov else None
    text = (getattr(item, "text", "") or "").strip()
    if not text and hasattr(item, "export_to_markdown"):
        try:
            text = item.export_to_markdown().strip()
        except Exception:  # a table that cannot render must not fail the file
            text = ""
    return page, text


def _page_count(data: bytes) -> int:
    from pypdf import PdfReader

    try:
        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception:  # a broken count only means one window
        return 0


def windows_for(total: int) -> list[tuple[int, int] | None]:
    """Page ranges of one file, or one unbounded pass for a short file."""
    if total <= WINDOW_PAGES:
        return [None]
    return [
        (start, min(start + WINDOW_PAGES - 1, total))
        for start in range(1, total + 1, WINDOW_PAGES)
    ]


def parse_pdf(
    data: bytes,
    on_window: Callable[[int, int, int], None] | None = None,
) -> list[tuple[int | None, str]]:
    """Return (page, text) pairs. Blocking: call it in a thread.

    ``on_window(first, last, total)`` runs before each window is read, so a
    caller can show which pages the worker is on now.
    """
    from docling.datamodel.base_models import ConversionStatus
    from docling_core.types.io import DocumentStream

    global _converter
    with _lock:
        if _converter is None:
            _converter = _build_converter()
        total = _page_count(data)
        windows = windows_for(total)

        pages: dict[int | None, list[str]] = {}
        for window in windows:
            if window is not None and on_window is not None:
                on_window(window[0], window[1], total)
            stream = DocumentStream(name="document.pdf", stream=io.BytesIO(data))
            result = _converter.convert(stream, page_range=window) if window else (
                _converter.convert(stream)
            )
            if result.status == ConversionStatus.PARTIAL_SUCCESS:
                log.warning("Docling read part of pages %s only", window)
            start = window[0] if window else 1
            for item, _level in result.document.iterate_items():
                page, text = _page_and_text(item)
                if not text:
                    continue
                # Docling may count a window from 1; the file counts from 1 too.
                if page is not None and page < start:
                    page = start + page - 1
                pages.setdefault(page, []).append(text)
            del result

    joined = [(page, "\n\n".join(parts)) for page, parts in pages.items()]
    if not joined:
        raise UnsupportedFile("The PDF has no text that could be read, even with OCR.")
    return sorted(joined, key=lambda pair: (pair[0] is None, pair[0] or 0))
