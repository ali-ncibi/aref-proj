from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.rbac import CurrentUser, DbSession
from app.db.models import AgentKnowledgeBase, AgentVersion, Document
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


@router.get("/documents/{document_id}/file")
async def document_file(document_id: uuid.UUID, user: CurrentUser, db: DbSession):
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
