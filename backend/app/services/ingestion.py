from __future__ import annotations

import asyncio
import logging
import uuid

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document
from app.db.session import get_sessionmaker
from app.ingestion.chunkers import split
from app.ingestion.parsers import parse
from app.llm.gateway import LLMGateway
from app.services.storage import Storage
from app.workers.queue import enqueue_ingest

log = logging.getLogger(__name__)

EMBED_BATCH = 32


async def ingest_document(document_id: uuid.UUID) -> None:
    """Parse, chunk and embed one document. Safe to run twice."""
    storage = Storage()
    async with get_sessionmaker()() as db:
        document = await db.get(Document, document_id)
        if document is None:
            log.warning("document %s no longer exists", document_id)
            return
        try:
            data = await storage.get_bytes(document.s3_key)
            pages = await asyncio.to_thread(parse, document.filename, data)
            pieces = await asyncio.to_thread(split, pages)
            if not pieces:
                raise ValueError("No text could be extracted from this file.")

            gateway = LLMGateway(db)
            embeddings = await gateway.embeddings()
            vectors: list[list[float]] = []
            for start in range(0, len(pieces), EMBED_BATCH):
                batch = [text for _, text in pieces[start : start + EMBED_BATCH]]
                vectors.extend(await embeddings.aembed_documents(batch))

            await _replace_chunks(db, document, pieces, vectors)
            document.status = "ready"
            document.error = None
            await db.commit()
            log.info("document %s ready with %s chunks", document_id, len(pieces))
        except Exception as exc:
            await db.rollback()
            document = await db.get(Document, document_id)
            if document is not None:
                document.status = "failed"
                document.error = str(exc)[:1000]
                await db.commit()
            log.warning("document %s failed: %s", document_id, exc)


async def queue_reindex(db: AsyncSession, documents: list[Document]) -> int:
    """Mark documents pending and queue one ingest job each."""
    ids = []
    for document in documents:
        document.status = "pending"
        document.error = None
        ids.append(document.id)
    await db.commit()
    for document_id in ids:
        await enqueue_ingest(document_id)
    return len(ids)


async def _replace_chunks(
    db: AsyncSession,
    document: Document,
    pieces: list[tuple[int | None, str]],
    vectors: list[list[float]],
) -> None:
    await db.execute(delete(Chunk).where(Chunk.document_id == document.id))
    for index, ((page, text), vector) in enumerate(zip(pieces, vectors, strict=True)):
        db.add(
            Chunk(
                document_id=document.id,
                knowledge_base_id=document.knowledge_base_id,
                category_id=document.category_id,
                chunk_index=index,
                text=text,
                page=page,
                embedding=vector,
            )
        )
    await db.flush()
