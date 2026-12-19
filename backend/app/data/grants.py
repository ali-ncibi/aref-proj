"""Access rules for agent grants."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models.agents import Agent
from app.data.models.grants import Grant
from app.data.models.identity import GroupMember


@dataclass
class EffectiveGrant:
    """The union of every grant that applies to one user and one agent."""

    agent_id: uuid.UUID
    grant_ids: list[uuid.UUID] = field(default_factory=list)
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None

    @property
    def expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= datetime.now(UTC)


def _merge(grants: list[Grant]) -> EffectiveGrant:
    """Merge grants permissively: a user keeps access if any of their grants allows it."""
    first = grants[0]

    def widest(values: list[int | None]) -> int | None:
        return None if any(v is None for v in values) else max(v for v in values if v is not None)

    expiries = [g.expires_at for g in grants if g.expires_at is not None]
    return EffectiveGrant(
        agent_id=first.agent_id,
        grant_ids=[g.id for g in grants],
        daily_message_limit=widest([g.daily_message_limit for g in grants]),
        monthly_token_limit=widest([g.monthly_token_limit for g in grants]),
        expires_at=max(expiries) if expiries else None,
    )


async def _grants_for(db: AsyncSession, user_id: uuid.UUID, agent_id: uuid.UUID) -> list[Grant]:
    group_ids = select(GroupMember.group_id).where(GroupMember.user_id == user_id)
    stmt = select(Grant).where(
        Grant.agent_id == agent_id,
        or_(
            (Grant.subject_type == "user") & (Grant.user_id == user_id),
            (Grant.subject_type == "group") & Grant.group_id.in_(group_ids),
        ),
    )
    return list((await db.scalars(stmt)).all())


async def resolve_grant(
    db: AsyncSession, user_id: uuid.UUID, agent_id: uuid.UUID
) -> EffectiveGrant | None:
    grants = await _grants_for(db, user_id, agent_id)
    if not grants:
        return None
    return _merge(grants)


async def resolve_all(db: AsyncSession, user_id: uuid.UUID) -> dict[uuid.UUID, EffectiveGrant]:
    """Every agent the user can reach, with the merged grant for each."""
    group_ids = select(GroupMember.group_id).where(GroupMember.user_id == user_id)
    stmt = select(Grant).where(
        or_(
            (Grant.subject_type == "user") & (Grant.user_id == user_id),
            (Grant.subject_type == "group") & Grant.group_id.in_(group_ids),
        )
    )
    by_agent: dict[uuid.UUID, list[Grant]] = {}
    for grant in (await db.scalars(stmt)).all():
        by_agent.setdefault(grant.agent_id, []).append(grant)
    return {agent_id: _merge(rows) for agent_id, rows in by_agent.items()}


async def granted_agents(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Agent, EffectiveGrant]]:
    grants = await resolve_all(db, user_id)
    if not grants:
        return []
    agents = (
        await db.scalars(
            select(Agent)
            .where(Agent.id.in_(grants.keys()), Agent.status == "published")
            .order_by(Agent.name)
        )
    ).all()
    return [(agent, grants[agent.id]) for agent in agents]
