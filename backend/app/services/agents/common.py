"""Shared agent version and draft machinery."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import DomainError
from app.data.models.agents import Agent, AgentKnowledgeBase, AgentTool, AgentVersion


class AgentError(DomainError):
    """An agent use case failed."""

    statuses = {"not_found": 404, "version_not_found": 404, "limit_reached": 403}


@dataclass
class AgentVersionInput:
    prompt: str = ""
    model: str = ""
    temperature: float | None = None
    max_tokens: int | None = None
    step_cap: int | None = None


@dataclass
class AgentUpdateInput:
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    step_cap: int | None = None
    tools: list[dict[str, Any]] | None = None
    knowledge_bases: list[dict[str, Any]] | None = None
    private_conversations: bool | None = None


async def _agent_or_error(db: AsyncSession, agent_id: uuid.UUID) -> Agent:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise AgentError("not_found", "Agent not found.")
    return agent


async def copy_tools_and_scopes(
    db: AsyncSession, source_id: uuid.UUID, target_id: uuid.UUID
) -> None:
    for tool in (
        await db.scalars(select(AgentTool).where(AgentTool.agent_version_id == source_id))
    ).all():
        db.add(
            AgentTool(
                agent_version_id=target_id,
                name=tool.name,
                kind=tool.kind,
                config=dict(tool.config or {}),
            )
        )
    for scope in (
        await db.scalars(
            select(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_version_id == source_id)
        )
    ).all():
        db.add(
            AgentKnowledgeBase(
                agent_version_id=target_id,
                knowledge_base_id=scope.knowledge_base_id,
                category_id=scope.category_id,
            )
        )
    await db.flush()


async def add_version(
    db: AsyncSession,
    agent: Agent,
    *,
    base: AgentVersion | None = None,
    created_by: uuid.UUID | None = None,
    values: AgentVersionInput | None = None,
    published_at: datetime | None = None,
) -> AgentVersion:
    """Create one agent version. A base version copies tools and KB scopes."""
    latest = await db.scalar(
        select(func.max(AgentVersion.version)).where(AgentVersion.agent_id == agent.id)
    )
    initial = values or AgentVersionInput(
        prompt=base.prompt if base else "",
        model=base.model if base else "",
        temperature=base.temperature if base else settings.default_temperature,
        max_tokens=base.max_tokens if base else settings.max_output_tokens,
        step_cap=base.step_cap if base else settings.default_step_cap,
    )
    version = AgentVersion(
        agent_id=agent.id,
        version=int(latest or 0) + 1,
        prompt=initial.prompt,
        model=initial.model,
        temperature=(
            initial.temperature if initial.temperature is not None else settings.default_temperature
        ),
        max_tokens=(
            initial.max_tokens if initial.max_tokens is not None else settings.max_output_tokens
        ),
        step_cap=(initial.step_cap if initial.step_cap is not None else settings.default_step_cap),
        created_by=created_by,
        published_at=published_at,
    )
    db.add(version)
    await db.flush()
    if base is not None:
        await copy_tools_and_scopes(db, base.id, version.id)
    return version


async def draft(db: AsyncSession, agent: Agent) -> AgentVersion:
    """Return the editable draft. A missing draft copies the published version."""
    row = await db.scalar(
        select(AgentVersion)
        .where(AgentVersion.agent_id == agent.id, AgentVersion.published_at.is_(None))
        .order_by(AgentVersion.version.desc())
    )
    if row is not None:
        return row
    base: AgentVersion | None = None
    if agent.published_version_id is not None:
        base = await db.get(AgentVersion, agent.published_version_id)
        if base is not None and base.agent_id != agent.id:
            base = None
    if base is None:
        base = await db.scalar(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent.id, AgentVersion.published_at.is_not(None))
            .order_by(AgentVersion.version.desc())
            .limit(1)
        )
    created = await add_version(db, agent, base=base, created_by=None)
    await db.commit()
    await db.refresh(created)
    return created


async def get_draft(db: AsyncSession, agent_id: uuid.UUID) -> tuple[Agent, AgentVersion]:
    agent = await _agent_or_error(db, agent_id)
    return agent, await draft(db, agent)
