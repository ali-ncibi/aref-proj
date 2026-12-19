from __future__ import annotations

import uuid

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentUser, DbSession
from app.schemas.documents import DocumentPageOut, DocumentTextOut
from app.services import document_preview

router = APIRouter(tags=["documents"])


@router.get("/documents/{document_id}/page", response_model=DocumentPageOut)
async def document_page(
    document_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    page: int = Query(default=1, ge=1),
    text: str = Query(default="", max_length=2000),
) -> DocumentPageOut:
    """Render one PDF page as an image and mark the cited passage on it."""
    return await document_preview.render_page(db, user, document_id, page, text)


@router.get("/documents/{document_id}/text", response_model=DocumentTextOut)
async def document_text(
    document_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> DocumentTextOut:
    """Read a Word, Excel, PowerPoint or text file for the source preview."""
    return await document_preview.read_text(db, user, document_id)


@router.get("/documents/{document_id}/file")
async def document_file(document_id: uuid.UUID, user: CurrentUser, db: DbSession):
    found = await document_preview.open_file(db, user, document_id)

    def iterator():
        try:
            yield from found.body.iter_chunks(1024 * 128)
        finally:
            found.body.close()

    headers = {"Content-Disposition": f'inline; filename="{found.filename}"'}
    if found.size:
        headers["Content-Length"] = str(found.size)
    return StreamingResponse(
        iterator(),
        media_type=found.content_type,
        headers=headers,
    )
