"""Knowledge base, category and document admin use cases."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import DomainError
from app.db.models import Category, Document, KnowledgeBase
from app.services import documents as document_service
from app.services.ingest_progress import DocumentProgress, read_many, to_progress
from app.services.tenant_limits import (
    TenantLimitReached,
    check_knowledge_base_room,
    check_storage,
)


class KnowledgeError(DomainError):
    """A knowledge admin request that cannot be completed."""


@dataclass
class DocumentListItem:
    document: Document
    progress: DocumentProgress | None = None


def _not_found(message: str) -> KnowledgeError:
    return KnowledgeError("not_found", message)


def check_upload_size(size: int | None) -> None:
    """Reject an empty or oversized upload before the route buffers its bytes."""
    if size is None:
        return
    if size <= 0:
        raise KnowledgeError("empty_file", "The file is empty.")
    if size > settings.max_upload_bytes:
        raise KnowledgeError("too_large", "The file is larger than the upload limit.")


async def _kb_or_error(db: AsyncSession, kb_id: uuid.UUID) -> KnowledgeBase:
    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None:
        raise _not_found("Knowledge base not found.")
    return kb


async def ensure_knowledge_base(db: AsyncSession, kb_id: uuid.UUID) -> KnowledgeBase:
    """Check that a knowledge base exists before reading an upload body."""
    return await _kb_or_error(db, kb_id)


async def list_knowledge_bases(db: AsyncSession) -> list[KnowledgeBase]:
    return list(
        (await db.scalars(select(KnowledgeBase).order_by(KnowledgeBase.name))).all()
    )


async def create_knowledge_base(
    db: AsyncSession, *, name: str, description: str
) -> KnowledgeBase:
    try:
        await check_knowledge_base_room(db)
    except TenantLimitReached as exc:
        raise KnowledgeError("limit_reached", exc.message) from exc
    kb = KnowledgeBase(name=name, description=description)
    db.add(kb)
    await db.commit()
    await db.refresh(kb)
    return kb


async def update_knowledge_base(
    db: AsyncSession, kb_id: uuid.UUID, *, name: str, description: str
) -> KnowledgeBase:
    kb = await _kb_or_error(db, kb_id)
    kb.name = name
    kb.description = description
    await db.commit()
    await db.refresh(kb)
    return kb


async def delete_knowledge_base(db: AsyncSession, kb_id: uuid.UUID) -> None:
    kb = await _kb_or_error(db, kb_id)
    documents = (
        await db.scalars(select(Document).where(Document.knowledge_base_id == kb.id))
    ).all()
    for document in documents:
        await document_service.delete_document(db, document)
    await db.delete(kb)
    await db.commit()


async def list_categories(db: AsyncSession, kb_id: uuid.UUID) -> list[Category]:
    await _kb_or_error(db, kb_id)
    return list(
        (
            await db.scalars(
                select(Category)
                .where(Category.knowledge_base_id == kb_id)
                .order_by(Category.name)
            )
        ).all()
    )


async def create_category(
    db: AsyncSession, kb_id: uuid.UUID, *, name: str
) -> Category:
    await _kb_or_error(db, kb_id)
    category = Category(knowledge_base_id=kb_id, name=name)
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return category


async def delete_category(db: AsyncSession, category_id: uuid.UUID) -> None:
    category = await db.get(Category, category_id)
    if category is None:
        raise _not_found("Category not found.")
    await db.delete(category)
    await db.commit()


async def list_documents(
    db: AsyncSession,
    *,
    status_filter: str | None = None,
    knowledge_base_id: uuid.UUID | None = None,
) -> list[DocumentListItem]:
    stmt = select(Document).order_by(Document.created_at.desc()).limit(200)
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if knowledge_base_id:
        stmt = stmt.where(Document.knowledge_base_id == knowledge_base_id)
    rows = (await db.scalars(stmt)).all()
    pending = [row.id for row in rows if row.status == "pending"]
    # One Redis read for every waiting file, so the list shows motion.
    states = await read_many(pending)
    out: list[DocumentListItem] = []
    for row in rows:
        raw = states.get(str(row.id))
        progress = to_progress(raw, row.updated_at) if raw is not None else None
        out.append(DocumentListItem(document=row, progress=progress))
    return out


async def upload_document(
    db: AsyncSession,
    kb_id: uuid.UUID,
    *,
    filename: str,
    content_type: str,
    data: bytes,
    category_id: uuid.UUID | None = None,
) -> Document:
    await _kb_or_error(db, kb_id)
    check_upload_size(len(data))
    try:
        await check_storage(db, len(data))
    except TenantLimitReached as exc:
        raise KnowledgeError("limit_reached", exc.message) from exc

    name = filename or "document"
    try:
        return await document_service.store_document(
            db,
            knowledge_base_id=kb_id,
            category_id=category_id,
            title=name,
            filename=name,
            content_type=content_type,
            data=data,
        )
    except document_service.DocumentStorageError as exc:
        raise KnowledgeError("storage_failed", "Could not store the file.") from exc


async def reindex_knowledge_base(db: AsyncSession, kb_id: uuid.UUID) -> int:
    await _kb_or_error(db, kb_id)
    documents = list(
        (
            await db.scalars(select(Document).where(Document.knowledge_base_id == kb_id))
        ).all()
    )
    return await document_service.queue_reindex(db, documents)


async def reindex_document(db: AsyncSession, document_id: uuid.UUID) -> Document:
    document = await db.get(Document, document_id)
    if document is None:
        raise _not_found("Document not found.")
    await document_service.reindex_document(db, document)
    return document


async def delete_document(db: AsyncSession, document_id: uuid.UUID) -> None:
    document = await db.get(Document, document_id)
    if document is None:
        raise _not_found("Document not found.")
    await document_service.delete_document(db, document)
    await db.commit()
