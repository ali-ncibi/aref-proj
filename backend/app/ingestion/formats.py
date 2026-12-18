"""Single source for file types that Aref can parse or preview."""

from __future__ import annotations

from pathlib import PurePosixPath

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".yaml", ".yml"}
HTML_SUFFIXES = {".html", ".htm"}

OFFICE_KINDS = {
    ".docx": "document",
    ".doc": "document",
    ".xlsx": "spreadsheet",
    ".xls": "spreadsheet",
    ".pptx": "presentation",
    ".ppt": "presentation",
}

SUPPORTED_SUFFIXES = {".pdf", ".docx"} | TEXT_SUFFIXES | HTML_SUFFIXES


def suffix_of(filename: str) -> str:
    return PurePosixPath(filename).suffix.lower()


def is_pdf(filename: str) -> bool:
    return suffix_of(filename) == ".pdf"


def is_supported_suffix(suffix: str) -> bool:
    return suffix.lower() in SUPPORTED_SUFFIXES


def kind_for(filename: str) -> str | None:
    """Preview kind: document, spreadsheet, presentation, text, or None."""
    suffix = suffix_of(filename)
    if suffix in OFFICE_KINDS:
        return OFFICE_KINDS[suffix]
    if suffix in TEXT_SUFFIXES or not suffix:
        return "text"
    return None
