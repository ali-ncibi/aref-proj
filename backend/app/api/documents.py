from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.rbac import CurrentUser, DbSession
from app.db.models import AgentKnowledgeBase, AgentVersion, Document
from app.schemas import DocumentPageOut, DocumentTextOut
from app.services import office, pdf_preview
from app.services.grants import resolve_all
from app.services.storage import Storage

router = APIRouter(tags=["documents"])


async def _allowed_knowledge_bases(db, user_id: uuid.UUID) -> set[uuid.UUID]:
    grants = await resolve_all(db, user_id)
    if not grants:
        return set()
    version_ids = (
        await db.scalars(
            select(AgentVersion.id).where(
                AgentVersion.agent_id.in_(grants.keys()),
                AgentVersion.published_at.is_not(None),
            )
        )
    ).all()
    if not version_ids:
        return set()
    rows = await db.scalars(
        select(AgentKnowledgeBase.knowledge_base_id).where(
            AgentKnowledgeBase.agent_version_id.in_(version_ids)
        )
    )
    return set(rows.all())


async def _document_for_user(db, user, document_id: uuid.UUID) -> Document:
    """Load a document and check that this user may open it."""
    document = await db.get(Document, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Document not found."},
        )
    allowed = await _allowed_knowledge_bases(db, user.id)
    if user.role != "admin" and document.knowledge_base_id not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "no_grant", "message": "You cannot open this document."},
        )
    return document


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
