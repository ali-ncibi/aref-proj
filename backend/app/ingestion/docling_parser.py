"""Docling PDF parser: text with page numbers, CPU only, one converter per process."""

from __future__ import annotations

import io
import logging
import threading
from typing import Any

from app.core.config import settings
from app.ingestion.parsers import UnsupportedFile

log = logging.getLogger(__name__)

# Docling loads ~500 MB of models. Build the converter once and run one
# conversion at a time, so a worker never holds two pipelines in memory.
_lock = threading.Lock()
_converter: Any = None


def _build_converter() -> Any:
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions()
    # OCR runs only on pages without a text layer (OcrMode.DEFAULT).
    options.do_ocr = True
    options.do_table_structure = True
    options.table_structure_options.mode = TableFormerMode.FAST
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


def parse_pdf(data: bytes) -> list[tuple[int | None, str]]:
    """Return (page, text) pairs. Blocking: call it in a thread."""
    from docling.datamodel.base_models import ConversionStatus
    from docling.datamodel.document import DocumentStream

    global _converter
    with _lock:
        if _converter is None:
            _converter = _build_converter()
        stream = DocumentStream(name="document.pdf", stream=io.BytesIO(data))
        result = _converter.convert(stream)
        pages: dict[int | None, list[str]] = {}
        for item, _level in result.document.iterate_items():
            page, text = _page_and_text(item)
            if text:
                pages.setdefault(page, []).append(text)

    if result.status == ConversionStatus.PARTIAL_SUCCESS:
        raise UnsupportedFile(
            "Reading this file took too long and stopped early. "
            "Split it into smaller files, or raise DOCLING_DOCUMENT_TIMEOUT."
        )

    joined = [(page, "\n\n".join(parts)) for page, parts in pages.items()]
    if not joined:
        raise UnsupportedFile("The PDF has no text that could be read, even with OCR.")
    return sorted(joined, key=lambda pair: (pair[0] is None, pair[0] or 0))
