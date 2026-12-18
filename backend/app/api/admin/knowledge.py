from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from app.api.errors import to_http
from app.core.rbac import AdminUser, DbSession
from app.schemas import (
    CategoryCreate,
    CategoryOut,
    DocumentOut,
    DocumentProgress,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    ReindexOut,
)
from app.services import knowledge as knowledge_service

router = APIRouter()

_KNOWLEDGE_STATUS = {
    "not_found": 404,
    "limit_reached": 403,
    "too_large": 413,
    "storage_failed": 502,
}


def _knowledge_error(exc: knowledge_service.KnowledgeError) -> HTTPException:
    return to_http(exc, _KNOWLEDGE_STATUS)


@router.get("/knowledge-bases", response_model=list[KnowledgeBaseOut])
async def list_knowledge_bases(admin: AdminUser, db: DbSession) -> list[KnowledgeBaseOut]:
    rows = await knowledge_service.list_knowledge_bases(db)
    return [KnowledgeBaseOut.model_validate(row) for row in rows]


@router.post("/knowledge-bases", response_model=KnowledgeBaseOut, status_code=201)
async def create_knowledge_base(
    body: KnowledgeBaseCreate, admin: AdminUser, db: DbSession
) -> KnowledgeBaseOut:
    try:
        kb = await knowledge_service.create_knowledge_base(
            db, name=body.name, description=body.description
        )
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
    return KnowledgeBaseOut.model_validate(kb)


@router.patch("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseOut)
async def update_knowledge_base(
    kb_id: uuid.UUID, body: KnowledgeBaseCreate, admin: AdminUser, db: DbSession
) -> KnowledgeBaseOut:
    try:
        kb = await knowledge_service.update_knowledge_base(
            db, kb_id, name=body.name, description=body.description
        )
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
    return KnowledgeBaseOut.model_validate(kb)


@router.delete("/knowledge-bases/{kb_id}", status_code=204)
async def delete_knowledge_base(kb_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    try:
        await knowledge_service.delete_knowledge_base(db, kb_id)
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc


@router.get("/knowledge-bases/{kb_id}/categories", response_model=list[CategoryOut])
async def list_categories(kb_id: uuid.UUID, admin: AdminUser, db: DbSession) -> list[CategoryOut]:
    try:
        rows = await knowledge_service.list_categories(db, kb_id)
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
    return [CategoryOut.model_validate(row) for row in rows]


@router.post("/knowledge-bases/{kb_id}/categories", response_model=CategoryOut, status_code=201)
async def create_category(
    kb_id: uuid.UUID, body: CategoryCreate, admin: AdminUser, db: DbSession
) -> CategoryOut:
    try:
        category = await knowledge_service.create_category(db, kb_id, name=body.name)
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
    return CategoryOut.model_validate(category)


@router.delete("/categories/{category_id}", status_code=204)
async def delete_category(category_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    try:
        await knowledge_service.delete_category(db, category_id)
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc


@router.get("/documents", response_model=list[DocumentOut])
async def list_documents(
    admin: AdminUser,
    db: DbSession,
    status_filter: str | None = Query(default=None, alias="status"),
    knowledge_base_id: uuid.UUID | None = None,
) -> list[DocumentOut]:
    rows = await knowledge_service.list_documents(
        db, status_filter=status_filter, knowledge_base_id=knowledge_base_id
    )
    out: list[DocumentOut] = []
    for row in rows:
        item = DocumentOut.model_validate(row.document)
        if row.progress is not None:
            item.progress = DocumentProgress(**row.progress)
        out.append(item)
    return out


@router.post("/knowledge-bases/{kb_id}/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    kb_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    file: Annotated[UploadFile, File()],
    category_id: Annotated[uuid.UUID | None, Form()] = None,
) -> DocumentOut:
    try:
        await knowledge_service.ensure_knowledge_base(db, kb_id)
        knowledge_service.check_upload_size(getattr(file, "size", None))
        data = await file.read()
        document = await knowledge_service.upload_document(
            db,
            kb_id,
            filename=file.filename or "document",
            content_type=file.content_type or "",
            data=data,
            category_id=category_id,
        )
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
    return DocumentOut.model_validate(document)


@router.post("/knowledge-bases/{kb_id}/reindex", response_model=ReindexOut)
async def reindex_knowledge_base(
    kb_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ReindexOut:
    """Re-parse every document of one knowledge base with the current parser."""
    try:
        queued = await knowledge_service.reindex_knowledge_base(db, kb_id)
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
    return ReindexOut(queued=queued)


@router.post("/documents/{document_id}/reindex", response_model=DocumentOut)
async def reindex_document(document_id: uuid.UUID, admin: AdminUser, db: DbSession) -> DocumentOut:
    try:
        document = await knowledge_service.reindex_document(db, document_id)
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
    return DocumentOut.model_validate(document)


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    try:
        await knowledge_service.delete_document(db, document_id)
    except knowledge_service.KnowledgeError as exc:
        raise _knowledge_error(exc) from exc
