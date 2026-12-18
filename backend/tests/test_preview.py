"""The source preview: the text of office files."""

import io
import zipfile

import pytest
from docx import Document

from app.adapters.office import NoText, extract_text, kind_of


def test_kind_of_reads_the_suffix() -> None:
    assert kind_of("report.docx") == "document"
    assert kind_of("budget.xlsx") == "spreadsheet"
    assert kind_of("deck.pptx") == "presentation"
    assert kind_of("notes.md") == "text"
    assert kind_of("photo.png") is None


def test_docx_text_keeps_the_paragraphs() -> None:
    document = Document()
    document.add_heading("Safety report", level=1)
    document.add_paragraph("The vault code is 8842-PLUM.")
    buffer = io.BytesIO()
    document.save(buffer)

    kind, text = extract_text("report.docx", buffer.getvalue())
    assert kind == "document"
    assert "Safety report" in text
    assert "8842-PLUM" in text


def test_xlsx_text_reads_the_shared_strings() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr(
            "xl/sharedStrings.xml",
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Revenue</t></si><si><t>1200</t></si></sst>",
        )
        package.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
            "</row></sheetData></worksheet>",
        )

    kind, text = extract_text("budget.xlsx", buffer.getvalue())
    assert kind == "spreadsheet"
    assert "Revenue | 1200" in text


def test_pptx_text_reads_the_slides() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr(
            "ppt/slides/slide1.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Quarterly review</a:t></a:r>"
            "</a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )

    kind, text = extract_text("deck.pptx", buffer.getvalue())
    assert kind == "presentation"
    assert "Slide 1" in text
    assert "Quarterly review" in text


def test_an_image_has_no_text() -> None:
    with pytest.raises(NoText):
        extract_text("photo.png", b"\x89PNG")
