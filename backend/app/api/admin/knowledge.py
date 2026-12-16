from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import select

from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.db.models import Category, Document, KnowledgeBase
from app.ingestion.connectors import content_hash
from app.schemas import (
    CategoryCreate,
    CategoryOut,
    DocumentOut,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    ReindexOut,
)
from app.services.ingest_progress import read_many, to_progress
from app.services.ingestion import queue_reindex
from app.services.storage import Storage, document_key
from app.services.tenant_limits import (
    TenantLimitReached,
    check_knowledge_base_room,
    check_storage,
)
from app.workers.queue import enqueue_ingest

router = APIRouter()


async def _kb_or_404(db, kb_id: uuid.UUID) -> KnowledgeBase:
    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Knowledge base not found."},
        )
    return kb


@router.get("/knowledge-bases", response_model=list[KnowledgeBaseOut])
async def list_knowledge_bases(admin: AdminUser, db: DbSession) -> list[KnowledgeBaseOut]:
    rows = (await db.scalars(select(KnowledgeBase).order_by(KnowledgeBase.name))).all()
    return [KnowledgeBaseOut.model_validate(row) for row in rows]


@router.post("/knowledge-bases", response_model=KnowledgeBaseOut, status_code=201)
async def create_knowledge_base(
    body: KnowledgeBaseCreate, admin: AdminUser, db: DbSession
) -> KnowledgeBaseOut:
    try:
        await check_knowledge_base_room(db)
    except TenantLimitReached as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "limit_reached", "message": exc.message},
        ) from exc
    kb = KnowledgeBase(name=body.name, description=body.description)
    db.add(kb)
    await db.commit()
    await db.refresh(kb)
    return KnowledgeBaseOut.model_validate(kb)


@router.patch("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseOut)
async def update_knowledge_base(
    kb_id: uuid.UUID, body: KnowledgeBaseCreate, admin: AdminUser, db: DbSession
) -> KnowledgeBaseOut:
    kb = await _kb_or_404(db, kb_id)
    kb.name = body.name
    kb.description = body.description
    await db.commit()
    await db.refresh(kb)
    return KnowledgeBaseOut.model_validate(kb)


@router.delete("/knowledge-bases/{kb_id}", status_code=204)
async def delete_knowledge_base(kb_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    kb = await _kb_or_404(db, kb_id)
    storage = Storage()
    documents = (
        await db.scalars(select(Document).where(Document.knowledge_base_id == kb.id))
    ).all()
    for document in documents:
        if document.s3_key:
            try:
                await storage.delete(document.s3_key)
            except Exception:
                pass
    await db.delete(kb)
    await db.commit()


@router.get("/knowledge-bases/{kb_id}/categories", response_model=list[CategoryOut])
async def list_categories(kb_id: uuid.UUID, admin: AdminUser, db: DbSession) -> list[CategoryOut]:
    await _kb_or_404(db, kb_id)
    rows = (
        await db.scalars(
            select(Category).where(Category.knowledge_base_id == kb_id).order_by(Category.name)
        )
    ).all()
    return [CategoryOut.model_validate(row) for row in rows]


@router.post("/knowledge-bases/{kb_id}/categories", response_model=CategoryOut, status_code=201)
async def create_category(
    kb_id: uuid.UUID, body: CategoryCreate, admin: AdminUser, db: DbSession
) -> CategoryOut:
    await _kb_or_404(db, kb_id)
    category = Category(knowledge_base_id=kb_id, name=body.name)
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return CategoryOut.model_validate(category)


@router.delete("/categories/{category_id}", status_code=204)
async def delete_category(category_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    category = await db.get(Category, category_id)
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Category not found."},
        )
    await db.delete(category)
    await db.commit()


@router.get("/documents", response_model=list[DocumentOut])
async def list_documents(
    admin: AdminUser,
    db: DbSession,
    status_filter: str | None = Query(default=None, alias="status"),
    knowledge_base_id: uuid.UUID | None = None,
) -> list[DocumentOut]:
    stmt = select(Document).order_by(Document.created_at.desc()).limit(200)
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if knowledge_base_id:
        stmt = stmt.where(Document.knowledge_base_id == knowledge_base_id)
    rows = (await db.scalars(stmt)).all()
    pending = [row.id for row in rows if row.status == "pending"]
    # One Redis read for every waiting file, so the list shows motion.
    states = await read_many(pending)
    out: list[DocumentOut] = []
    for row in rows:
        item = DocumentOut.model_validate(row)
        raw = states.get(str(row.id))
        if raw is not None:
            item.progress = to_progress(raw, row.updated_at)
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
    await _kb_or_404(db, kb_id)
    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "empty_file", "message": "The file is empty."},
        )
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "too_large", "message": "The file is larger than the upload limit."},
        )
    try:
        await check_storage(db, len(data))
    except TenantLimitReached as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "limit_reached", "message": exc.message},
        ) from exc

    document = Document(
        knowledge_base_id=kb_id,
        category_id=category_id,
        title=file.filename or "document",
        filename=file.filename or "document",
        content_type=file.content_type or "",
        size_bytes=len(data),
        s3_key="",
        source="upload",
        content_hash=content_hash(data),
        status="pending",
    )
    db.add(document)
    await db.flush()
    document.s3_key = document_key(document.id, document.filename)
    await db.commit()
    await db.refresh(document)

    try:
        await Storage().put_bytes(document.s3_key, data, document.content_type)
    except Exception as exc:
        document.status = "failed"
        document.error = f"Upload to the object store failed: {exc}"[:1000]
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "storage_failed", "message": "Could not store the file."},
        ) from exc

    await enqueue_ingest(document.id)
    return DocumentOut.model_validate(document)


@router.post("/knowledge-bases/{kb_id}/reindex", response_model=ReindexOut)
async def reindex_knowledge_base(
    kb_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ReindexOut:
    """Re-parse every document of one knowledge base with the current parser."""
    await _kb_or_404(db, kb_id)
    documents = list(
        (
            await db.scalars(
                select(Document).where(Document.knowledge_base_id == kb_id)
            )
        ).all()
    )
    return ReindexOut(queued=await queue_reindex(db, documents))


@router.post("/documents/{document_id}/reindex", response_model=DocumentOut)
async def reindex_document(document_id: uuid.UUID, admin: AdminUser, db: DbSession) -> DocumentOut:
    document = await db.get(Document, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Document not found."},
        )
    document.status = "pending"
    document.error = None
    await db.commit()
    await db.refresh(document)
    await enqueue_ingest(document.id)
    return DocumentOut.model_validate(document)


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    document = await db.get(Document, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Document not found."},
        )
    if document.s3_key:
        try:
            await Storage().delete(document.s3_key)
        except Exception:
            pass
    await db.delete(document)
    await db.commit()

