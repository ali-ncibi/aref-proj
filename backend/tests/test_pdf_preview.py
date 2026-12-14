"""The page preview must find a passage in extracted text and box it per line."""

from app.services.pdf_preview import _boxes, _locate, snippet_for

# One text line at y 700..712, then a second line lower on the page.
LINES = {"first": (100.0, 712.0), "second": (100.0, 640.0)}


def charbox(index: int):
    width = 6.0
    if index < 27:
        left, top = LINES["first"][0] + index * width, LINES["first"][1]
    else:
        left, top = 100.0 + (index - 28) * width, LINES["second"][1]
    return (left, top - 12.0, left + width, top)


def test_locate_ignores_line_breaks():
    page = "The vault code\nis  8842-PLUM.\nOnly the facilities team may use it."
    found = _locate(page, "The vault code is 8842-PLUM. Only the facilities team may use it.")
    assert found is not None
    start, end = found
    assert page[start:].startswith("The vault")


def test_locate_falls_back_to_long_words():
    # A parser can read a heading before a name that sits at the top of the page.
    page = "Ali Ncibi\nAI / ML Engineer\ncontact@example.com\nSUMMARY\nAI Engineer with experience"
    snippet = "SUMMARY Ali Ncibi AI / ML Engineer contact@example.com"
    found = _locate(page, snippet)
    assert found is not None
    start, end = found
    assert page[start:end].startswith("Engineer")
    assert "SUMMARY" in page[start:end]


def test_locate_returns_none_for_absent_text():
    assert _locate("Shipments leave on Monday.", "The vault code is 8842-PLUM.") is None


def test_locate_accepts_a_long_prefix():
    page = "x" * 400 + "The vault code is 8842-PLUM."
    assert _locate(page, snippet_for("The vault code is 8842-PLUM.")) is not None


def test_boxes_make_one_bar_per_line():
    text = "The vault code is 8842-PLUM.\nOnly the facilities team may use it."
    start = 0
    end = len(text)
    boxes = _boxes(text, start, end, charbox)
    assert len(boxes) == 2
    first, second = boxes
    assert first[2] - first[0] > 100  # the whole first line
    assert first[3] == 712.0
    assert second[3] == 640.0


def test_boxes_keep_a_wide_gap_apart():
    text = "Left    Right"
    boxes = _boxes(text, 0, len(text), charbox)
    assert len(boxes) == 2
