from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.queue import enqueue_ingest
from app.db.models import Document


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
