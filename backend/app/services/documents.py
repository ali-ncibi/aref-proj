"""Document storage and ingestion queue use cases."""

from __future__ import annotations

import hashlib
import logging
import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.queue import enqueue_ingest
from app.adapters.storage import Storage, document_key
from app.core.errors import DomainError
from app.data.grants import resolve_all
from app.data.models.agents import AgentKnowledgeBase, AgentVersion
from app.data.models.identity import User
from app.data.models.knowledge import Chunk, Document

log = logging.getLogger(__name__)


class DocumentStorageError(Exception):
    """The object store could not accept a document file."""


class DocumentAccessError(DomainError):
    """A user may not see a document, or it does not exist."""

    statuses = {"no_grant": 403}
    default_status = 404


async def allowed_knowledge_bases(db: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    """The knowledge bases that this user's published agent grants include."""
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


async def document_for_user(db: AsyncSession, user: User, document_id: uuid.UUID) -> Document:
    """Load a document and check that this user may open it."""
    document = await db.get(Document, document_id)
    if document is None:
        raise DocumentAccessError("not_found", "Document not found.")
    allowed = await allowed_knowledge_bases(db, user.id)
    if user.role != "admin" and document.knowledge_base_id not in allowed:
        raise DocumentAccessError("no_grant", "You cannot open this document.")
    return document


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def _put_document_bytes(db: AsyncSession, document: Document, data: bytes) -> None:
    """Store bytes for a document row. Raises DocumentStorageError on S3 failure."""
    try:
        if not document.s3_key:
            document.s3_key = document_key(document.id, document.filename)
        await Storage().put_bytes(document.s3_key, data, document.content_type)
    except Exception as exc:
        document.status = "failed"
        document.error = f"Upload to the object store failed: {exc}"[:1000]
        await db.commit()
        raise DocumentStorageError(str(exc)) from exc
    document.status = "pending"
    document.error = None


async def write_document_file(db: AsyncSession, document: Document, data: bytes) -> Document:
    """Store bytes for a document row and mark it pending. Raises on S3 failure."""
    await _put_document_bytes(db, document, data)
    await db.commit()
    await db.refresh(document)
    return document


async def store_document(
    db: AsyncSession,
    *,
    knowledge_base_id: uuid.UUID,
    title: str,
    filename: str,
    content_type: str,
    data: bytes,
    source: str = "upload",
    category_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    enqueue: bool = True,
) -> Document:
    """Create a document row, store its bytes, and queue ingestion."""
    document = Document(
        knowledge_base_id=knowledge_base_id,
        category_id=category_id,
        title=title,
        filename=filename,
        content_type=content_type,
        size_bytes=len(data),
        s3_key="",
        source=source,
        content_hash=content_hash(data),
        status="pending",
    )
    if tenant_id is not None:
        document.tenant_id = tenant_id
    db.add(document)
    await db.flush()
    document.s3_key = document_key(document.id, filename)
    await db.commit()
    await db.refresh(document)
    await _put_document_bytes(db, document, data)
    if enqueue:
        await enqueue_ingest(document.id)
    return document


async def queue_reindex(db: AsyncSession, documents: list[Document]) -> int:
    """Mark documents pending and queue one ingest job each."""
    ids = []
    for document in documents:
        document.status = "pending"
        document.error = None
        ids.append(document.id)
    await db.commit()
    queued = 0
    for document_id in ids:
        if await enqueue_ingest(document_id):
            queued += 1
    return queued


async def reindex_document(db: AsyncSession, document: Document) -> None:
    document.status = "pending"
    document.error = None
    await db.commit()
    await db.refresh(document)
    await enqueue_ingest(document.id)


async def delete_document(db: AsyncSession, document: Document) -> None:
    """Remove a document, its chunks and its stored bytes. Caller commits."""
    if document.s3_key:
        try:
            await Storage().delete(document.s3_key)
        except Exception:
            log.warning("could not delete %s from storage", document.s3_key)
    await db.execute(delete(Chunk).where(Chunk.document_id == document.id))
    await db.delete(document)


async def requeue_pending(db: AsyncSession, *, cutoff, limit: int) -> int:
    """Queue pending documents older than cutoff again in the current tenant."""
    rows = (
        await db.scalars(
            select(Document)
            .where(Document.status == "pending", Document.updated_at < cutoff)
            .limit(limit)
        )
    ).all()
    queued = 0
    for document in rows:
        if await enqueue_ingest(document.id):
            queued += 1
    return queued
