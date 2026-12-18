from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import to_http
from app.core.rbac import CurrentUser, DbSession
from app.db.models import Document, User
from app.schemas import DocumentPageOut, DocumentTextOut
from app.services import office, pdf_preview
from app.services.documents import (
    DocumentAccessError,
    document_for_user,
)
from app.services.storage import Storage

router = APIRouter(tags=["documents"])


def _document_error(exc: DocumentAccessError) -> HTTPException:
    return to_http(
        exc,
        {"no_grant": status.HTTP_403_FORBIDDEN},
        default=status.HTTP_404_NOT_FOUND,
    )


async def _document_for_user(
    db: AsyncSession, user: User, document_id: uuid.UUID
) -> Document:
    try:
        return await document_for_user(db, user, document_id)
    except DocumentAccessError as exc:
        raise _document_error(exc) from exc


@router.get("/documents/{document_id}/page", response_model=DocumentPageOut)
async def document_page(
    document_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    page: int = Query(default=1, ge=1),
    text: str = Query(default="", max_length=2000),
) -> DocumentPageOut:
    """Render one PDF page as an image and mark the cited passage on it."""
    document = await _document_for_user(db, user, document_id)
    if not pdf_preview.is_pdf(document.filename):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "not_pdf", "message": "This file has no pages to show."},
        )

    storage = Storage()
    data = await storage.get_bytes(document.s3_key)
    try:
        rendered = await asyncio.to_thread(pdf_preview.render_page, data, page, text)
    except pdf_preview.PageMissing as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "page_not_found", "message": str(exc)},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "render_failed", "message": "Could not read this page."},
        ) from exc
    return DocumentPageOut(filename=document.filename, **rendered)


@router.get("/documents/{document_id}/text", response_model=DocumentTextOut)
async def document_text(
    document_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> DocumentTextOut:
    """Read a Word, Excel, PowerPoint or text file for the source preview."""
    document = await _document_for_user(db, user, document_id)
    if office.kind_of(document.filename) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "no_text", "message": "This file type cannot be shown in the preview."},
        )

    storage = Storage()
    data = await storage.get_bytes(document.s3_key)
    try:
        kind, text = await asyncio.to_thread(office.extract_text, document.filename, data)
    except office.NoText as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "no_text", "message": str(exc)},
        ) from exc
    return DocumentTextOut(filename=document.filename, kind=kind, text=text)


@router.get("/documents/{document_id}/file")
async def document_file(document_id: uuid.UUID, user: CurrentUser, db: DbSession):
    document = await _document_for_user(db, user, document_id)

    storage = Storage()
    body, size = await asyncio.to_thread(storage.stream, document.s3_key)

    def iterator():
        try:
            yield from body.iter_chunks(1024 * 128)
        finally:
            body.close()

    headers = {"Content-Disposition": f'inline; filename="{document.filename}"'}
    if size:
        headers["Content-Length"] = str(size)
    return StreamingResponse(
        iterator(),
        media_type=document.content_type or "application/octet-stream",
        headers=headers,
    )
