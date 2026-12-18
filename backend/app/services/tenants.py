"""Tenant purge use case: database rows, stored files and cached counters."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import delete_threads
from app.core.redis import get_redis
from app.db.models import Conversation, Document, Tenant, User
from app.services.audit import record
from app.services.storage import Storage


async def _purge_redis(patterns: list[str]) -> int:
    redis = get_redis()
    removed = 0
    for pattern in patterns:
        cursor = 0
        while True:
            cursor, keys = await redis.scan(cursor=cursor, match=pattern, count=500)
            if keys:
                removed += len(keys)
                await redis.delete(*keys)
            if cursor == 0:
                break
    return removed


async def purge_tenant_data(
    db: AsyncSession, tenant: Tenant, actor_email: str
) -> dict[str, int]:
    """Remove one tenant, its files and its cached counters. Not reversible."""
    tenant_id = tenant.id
    name = tenant.name
    user_ids = list(await db.scalars(select(User.id).where(User.tenant_id == tenant_id)))
    document_ids = list(
        await db.scalars(select(Document.id).where(Document.tenant_id == tenant_id))
    )
    conversation_ids = list(
        await db.scalars(select(Conversation.id).where(Conversation.tenant_id == tenant_id))
    )
    patterns = [f"tenant:{tenant_id}:*"]
    patterns += [f"quota:{tenant_id}:pub:*", f"ratelimit:{tenant_id}:pub:*"]
    patterns += [f"quota:msg:{item}:*" for item in user_ids]
    patterns += [f"quota:tokens:{item}:*" for item in user_ids]
    patterns += [f"ingest:progress:{item}" for item in document_ids]
    files = await Storage().delete_prefix(f"tenants/{tenant_id}/")
    keys = await _purge_redis(patterns)
    await db.delete(tenant)
    await record(
        db,
        actor_email,
        "tenant.purged",
        name,
        f"{len(user_ids)} users, {len(document_ids)} documents, {files} files, {keys} cached keys.",
    )
    await db.commit()
    await delete_threads(conversation_ids)
    return {
        "users": len(user_ids),
        "documents": len(document_ids),
        "files": files,
        "cached_keys": keys,
    }
