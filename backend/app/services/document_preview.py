"""Document preview use cases: PDF pages, office text and raw file access."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import office, pdf_preview
from app.adapters.storage import Storage
from app.core.errors import DomainError
from app.data.models.identity import User
from app.schemas.documents import DocumentPageOut, DocumentTextOut
from app.services.documents import document_for_user


class PreviewError(DomainError):
    """A document preview cannot be shown."""

    statuses = {"not_pdf": 400, "page_not_found": 404, "render_failed": 422, "no_text": 422}


@dataclass
class DocumentFile:
    """A file body ready to stream to the browser."""

    body: Any
    size: int | None
    filename: str
    content_type: str


async def render_page(
    db: AsyncSession, user: User, document_id: uuid.UUID, page: int, text: str
) -> DocumentPageOut:
    """Render one PDF page as an image and mark the cited passage on it."""
    document = await document_for_user(db, user, document_id)
    if not pdf_preview.is_pdf(document.filename):
        raise PreviewError("not_pdf", "This file has no pages to show.")
    data = await Storage().get_bytes(document.s3_key)
    try:
        rendered = await asyncio.to_thread(pdf_preview.render_page, data, page, text)
    except pdf_preview.PageMissing as exc:
        raise PreviewError("page_not_found", str(exc)) from exc
    except Exception as exc:
        raise PreviewError("render_failed", "Could not read this page.") from exc
    return DocumentPageOut(filename=document.filename, **rendered)


async def read_text(db: AsyncSession, user: User, document_id: uuid.UUID) -> DocumentTextOut:
    """Read a Word, Excel, PowerPoint or text file for the source preview."""
    document = await document_for_user(db, user, document_id)
    if office.kind_of(document.filename) is None:
        raise PreviewError("no_text", "This file type cannot be shown in the preview.")
    data = await Storage().get_bytes(document.s3_key)
    try:
        kind, text = await asyncio.to_thread(office.extract_text, document.filename, data)
    except office.NoText as exc:
        raise PreviewError("no_text", str(exc)) from exc
    return DocumentTextOut(filename=document.filename, kind=kind, text=text)


async def open_file(db: AsyncSession, user: User, document_id: uuid.UUID) -> DocumentFile:
    """Check access and open the stored file for inline viewing."""
    document = await document_for_user(db, user, document_id)
    body, size = await asyncio.to_thread(Storage().stream, document.s3_key)
    return DocumentFile(
        body=body,
        size=size,
        filename=document.filename,
        content_type=document.content_type or "application/octet-stream",
    )
