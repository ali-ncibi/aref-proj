from __future__ import annotations

import asyncio
import logging
import uuid

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import Chunk, Document
from app.ingestion.chunkers import split
from app.ingestion.parsers import parse
from app.llm.embeddings import embed_texts
from app.llm.gateway import LLMGateway
from app.services import ingest_progress, pdf_preview
from app.services import usage as usage_service
from app.services.storage import Storage
from app.workers.queue import enqueue_ingest, open_row_scope, scoped_session

log = logging.getLogger(__name__)


def _window_reporter(progress: ingest_progress.IngestProgress):
    """Say which pages the parser is on now."""

    def report(first: int, last: int, total: int) -> None:
        progress.update(stage="reading", page_from=first, page=last, total_pages=total)

    return report


def _piece_reporter(progress: ingest_progress.IngestProgress):
    """Say how many passages are measured."""

    def report(done: int, total: int) -> None:
        progress.update(stage="marking", done=done, total=total)

    return report


async def ingest_document(document_id: uuid.UUID) -> None:
    """Parse, chunk and embed one document. Safe to run twice."""
    storage = Storage()
    async with scoped_session() as db:
        # The row names the tenant; every query after this one stays inside it.
        document = await open_row_scope(db, Document, document_id)
        if document is None:
            log.warning("document %s no longer exists", document_id)
            return
        # A job can outlive its purpose: a reindex ran, or the file was read
        # before. Only a pending document needs work.
        if document.status != "pending":
            log.info("skip document %s, status is %s", document_id, document.status)
            return
        progress = ingest_progress.IngestProgress(document.id)
        progress.update(stage="reading")
        try:
            data = await storage.get_bytes(document.s3_key)
            pages = await asyncio.to_thread(
                parse, document.filename, data, _window_reporter(progress)
            )
            pieces = await asyncio.to_thread(split, pages)
            if not pieces:
                raise ValueError("No text could be extracted from this file.")
            progress.update(stage="indexing", done=0, total=len(pieces))

            # Find where each passage sits on its page, once. A PDF that cannot
            # be measured still ingests; only the highlight is lost.
            boxes: list[list[dict]] = [[] for _ in pieces]
            if pdf_preview.is_pdf(document.filename):
                progress.update(stage="marking", done=0, total=len(pieces))
                try:
                    boxes = await asyncio.to_thread(
                        pdf_preview.boxes_for_pieces, data, pieces, _piece_reporter(progress)
                    )
                except Exception as exc:  # noqa: BLE001 - the highlight is optional
                    log.warning("no boxes for %s: %s", document_id, exc)

            gateway = LLMGateway(db)
            provider = await gateway.provider("embedding")
            vectors: list[list[float]] = []
            embedding_tokens = 0
            for start in range(0, len(pieces), settings.embed_batch):
                batch = [text for _, text in pieces[start : start + settings.embed_batch]]
                result = await embed_texts(provider, batch)
                vectors.extend(result.vectors)
                embedding_tokens += result.tokens
                progress.update(
                    stage="indexing",
                    done=min(start + settings.embed_batch, len(pieces)),
                    total=len(pieces),
                )

            await _replace_chunks(db, document, pieces, vectors, boxes)
            await usage_service.record(
                db,
                user_id=None,
                agent_id=None,
                run_id=None,
                prompt_tokens=0,
                completion_tokens=0,
                embedding_tokens=embedding_tokens,
            )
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
    queued = 0
    for document_id in ids:
        # A document that already waits for a job is not queued twice.
        if await enqueue_ingest(document_id):
            queued += 1
    return queued


async def _replace_chunks(
    db: AsyncSession,
    document: Document,
    pieces: list[tuple[int | None, str]],
    vectors: list[list[float]],
    boxes: list[list[dict]],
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
                boxes=boxes[index] or None,
                embedding=vector,
            )
        )
    await db.flush()
