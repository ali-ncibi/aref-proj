"""Read Agent version configuration shared by chat and evaluations."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models.agents import AgentKnowledgeBase


async def scopes_for(
    db: AsyncSession, version_id: uuid.UUID
) -> list[tuple[uuid.UUID, uuid.UUID | None]]:
    """Knowledge base and category pairs attached to one agent version."""
    rows = (
        await db.scalars(
            select(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_version_id == version_id)
        )
    ).all()
    return [(row.knowledge_base_id, row.category_id) for row in rows]
