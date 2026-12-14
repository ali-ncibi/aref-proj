"""Read the text of a Word, Excel or PowerPoint file for the source preview.

The files are zip packages of XML, so the standard library reads them. No
converter is needed, and the text keeps the reading order of the file.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from docx import Document as DocxDocument

from app.core.config import settings
from app.ingestion.parsers import TEXT_SUFFIXES

SHEET_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
SLIDE_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"

KINDS = {
    ".docx": "document",
    ".doc": "document",
    ".xlsx": "spreadsheet",
    ".xls": "spreadsheet",
    ".pptx": "presentation",
    ".ppt": "presentation",
}


class NoText(Exception):
    """This file type has no text to show."""


def kind_of(filename: str) -> str | None:
    suffix = Path(filename).suffix.lower()
    if suffix in KINDS:
        return KINDS[suffix]
    if suffix in TEXT_SUFFIXES or not suffix:
        return "text"
    return None


def _docx_text(data: bytes) -> str:
    document = DocxDocument(io.BytesIO(data))
    parts = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            line = " | ".join(cell for cell in cells if cell)
            if line:
                parts.append(line)
    return "\n".join(parts)


def _xlsx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = package.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ElementTree.fromstring(package.read("xl/sharedStrings.xml"))
            shared = [
                "".join(node.text or "" for node in item.iter(f"{SHEET_NS}t"))
                for item in root.findall(f"{SHEET_NS}si")
            ]

        sheets = sorted(
            (name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)),
            key=lambda name: int(re.search(r"(\d+)\.xml$", name).group(1)),  # type: ignore[union-attr]
        )
        parts: list[str] = []
        for index, sheet in enumerate(sheets, start=1):
            root = ElementTree.fromstring(package.read(sheet))
            rows: list[str] = []
            for row in root.iter(f"{SHEET_NS}row"):
                cells: list[str] = []
                for cell in row.findall(f"{SHEET_NS}c"):
                    kind = cell.get("t")
                    value = cell.find(f"{SHEET_NS}v")
                    raw = value.text if value is not None else ""
                    if kind == "s" and raw:
                        position = int(raw)
                        cells.append(shared[position] if 0 <= position < len(shared) else "")
                    elif kind == "inlineStr":
                        cells.append(
                            "".join(node.text or "" for node in cell.iter(f"{SHEET_NS}t"))
                        )
                    else:
                        cells.append(raw or "")
                line = " | ".join(cell for cell in cells if cell).strip()
                if line:
                    rows.append(line)
            if rows:
                parts.append(f"Sheet {index}\n" + "\n".join(rows))
        return "\n\n".join(parts)


def _pptx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        slides = []
        for name in package.namelist():
            match = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
            if match:
                slides.append((int(match.group(1)), name))
        parts: list[str] = []
        for number, name in sorted(slides):
            root = ElementTree.fromstring(package.read(name))
            lines: list[str] = []
            for paragraph in root.iter(f"{SLIDE_NS}p"):
                text = "".join(node.text or "" for node in paragraph.iter(f"{SLIDE_NS}t"))
                if text.strip():
                    lines.append(text.strip())
            if lines:
                parts.append(f"Slide {number}\n" + "\n".join(lines))
        return "\n\n".join(parts)


def extract_text(filename: str, data: bytes) -> tuple[str, str]:
    """Return the file kind and its text. Raises NoText for other types."""
    kind = kind_of(filename)
    if kind is None:
        raise NoText("This file type cannot be shown in the preview.")
    try:
        if kind == "document":
            text = _docx_text(data)
        elif kind == "spreadsheet":
            text = _xlsx_text(data)
        elif kind == "presentation":
            text = _pptx_text(data)
        else:
            text = data.decode("utf-8", errors="ignore")
    except NoText:
        raise
    except Exception as exc:  # a broken package is a preview problem, not a crash
        raise NoText(f"This file could not be read: {exc}") from exc
    if not text.strip():
        raise NoText("This file has no text to show.")
    # A preview is a few screens of text, not a full copy of a large file.
    return kind, text[: settings.office_max_chars]
