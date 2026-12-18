from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class PageHighlight(BaseModel):
    """One marked part of a page, in page points with the origin at the top left."""

    x: float
    y: float
    width: float
    height: float


class Citation(BaseModel):
    document_id: uuid.UUID
    title: str
    page: int | None = None
    snippet: str = ""
    number: int | None = None
    boxes: list[PageHighlight] = Field(default_factory=list)


class DocumentPageOut(BaseModel):
    """One rendered PDF page and the boxes of the cited passage."""

    filename: str = ""
    page: int
    page_count: int
    width: float
    height: float
    has_text: bool = True
    image: str
    highlights: list[PageHighlight] = Field(default_factory=list)


class DocumentTextOut(BaseModel):
    """The text of a Word, Excel, PowerPoint or plain text file."""

    filename: str = ""
    kind: str
    text: str
