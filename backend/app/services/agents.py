"""Agent use cases: versions, publishing, tools, scopes and lifecycle."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import DomainError
from app.db.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    AgentVersion,
    Conversation,
)
from app.services.agent_schemas import (
    AgentDetail,
    AgentOut,
    AgentToolOut,
    AgentVersionOut,
    KbScope,
)
from app.services.tenant_limits import TenantLimitReached, check_agent_room
from app.services.threads import (
    clear_agent_cache,
    clear_threads,
)


class AgentError(DomainError):
    """An agent use case failed."""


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


@dataclass
class AgentToolSpec:
    name: str
    kind: str = "builtin"
    config: dict[str, Any] = field(default_factory=dict)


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
            select(AgentKnowledgeBase).where(
                AgentKnowledgeBase.agent_version_id == source_id
            )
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
            initial.temperature
            if initial.temperature is not None
            else settings.default_temperature
        ),
        max_tokens=(
            initial.max_tokens
            if initial.max_tokens is not None
            else settings.max_output_tokens
        ),
        step_cap=(
            initial.step_cap if initial.step_cap is not None else settings.default_step_cap
        ),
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
    # A read of a published-only agent creates the draft it returns, so keep it.
    await db.commit()
    await db.refresh(created)
    return created


async def get_draft(
    db: AsyncSession, agent_id: uuid.UUID
) -> tuple[Agent, AgentVersion]:
    agent = await _agent_or_error(db, agent_id)
    return agent, await draft(db, agent)


async def detail(db: AsyncSession, agent: Agent) -> AgentDetail:
    current_draft = await draft(db, agent)
    version_rows = (
        await db.scalars(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent.id)
            .order_by(AgentVersion.version.desc())
        )
    ).all()
    version_ids = [row.id for row in version_rows]
    version_tools: dict[uuid.UUID, list[AgentToolOut]] = {}
    version_scopes: dict[uuid.UUID, list[KbScope]] = {}
    if version_ids:
        for tool in (
            await db.scalars(
                select(AgentTool)
                .where(AgentTool.agent_version_id.in_(version_ids))
                .order_by(AgentTool.name)
            )
        ).all():
            version_tools.setdefault(tool.agent_version_id, []).append(
                AgentToolOut.model_validate(tool)
            )
        for scope in (
            await db.scalars(
                select(AgentKnowledgeBase)
                .where(AgentKnowledgeBase.agent_version_id.in_(version_ids))
                .order_by(AgentKnowledgeBase.knowledge_base_id)
            )
        ).all():
            version_scopes.setdefault(scope.agent_version_id, []).append(
                KbScope(
                    knowledge_base_id=scope.knowledge_base_id,
                    category_id=scope.category_id,
                )
            )
    versions = [
        AgentVersionOut(
            id=row.id,
            version=row.version,
            prompt=row.prompt,
            model=row.model,
            temperature=row.temperature,
            max_tokens=row.max_tokens,
            step_cap=row.step_cap,
            published_at=row.published_at,
            created_at=row.created_at,
            tools=version_tools.get(row.id, []),
            knowledge_bases=version_scopes.get(row.id, []),
        )
        for row in version_rows
    ]
    return AgentDetail(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        status=agent.status,
        private_conversations=agent.private_conversations,
        published_version_id=agent.published_version_id,
        updated_at=agent.updated_at,
        draft_version_id=current_draft.id,
        prompt=current_draft.prompt,
        model=current_draft.model,
        temperature=current_draft.temperature,
        max_tokens=current_draft.max_tokens,
        step_cap=current_draft.step_cap,
        tools=version_tools.get(current_draft.id, []),
        knowledge_bases=version_scopes.get(current_draft.id, []),
        versions=versions,
    )


async def list_agents(db: AsyncSession) -> list[AgentOut]:
    rows = (await db.scalars(select(Agent).order_by(Agent.name))).all()
    return [AgentOut.model_validate(row) for row in rows]


async def create_agent(
    db: AsyncSession,
    *,
    name: str,
    description: str,
    created_by: uuid.UUID | None,
    initial: AgentVersionInput | None = None,
    publish: bool = False,
) -> AgentDetail:
    try:
        await check_agent_room(db)
    except TenantLimitReached as exc:
        raise AgentError("limit_reached", exc.message) from exc
    agent = Agent(name=name, description=description, created_by=created_by)
    db.add(agent)
    await db.flush()
    version = await add_version(db, agent, created_by=created_by, values=initial)
    if publish:
        await publish_version(db, agent, version, created_by)
    await db.commit()
    await db.refresh(agent)
    return await detail(db, agent)


async def get_agent(db: AsyncSession, agent_id: uuid.UUID) -> AgentDetail:
    agent = await _agent_or_error(db, agent_id)
    return await detail(db, agent)


async def apply_version(
    db: AsyncSession, target: AgentVersion, source: AgentVersion
) -> None:
    """Copy one version's full configuration into the editable draft."""
    target.prompt = source.prompt
    target.model = source.model
    target.temperature = source.temperature
    target.max_tokens = source.max_tokens
    target.step_cap = source.step_cap
    await db.flush()
    await db.execute(delete(AgentTool).where(AgentTool.agent_version_id == target.id))
    await db.execute(
        delete(AgentKnowledgeBase).where(
            AgentKnowledgeBase.agent_version_id == target.id
        )
    )
    await copy_tools_and_scopes(db, source.id, target.id)


async def publish_version(
    db: AsyncSession,
    agent: Agent,
    version: AgentVersion,
    admin_id: uuid.UUID | None,
) -> AgentVersion:
    if not version.prompt.strip():
        raise AgentError("empty_prompt", "Add a system prompt before publishing.")
    if version.published_at is None:
        version.published_at = datetime.now(UTC)
    agent.published_version_id = version.id
    agent.status = "published"
    await db.flush()
    return await add_version(db, agent, base=version, created_by=admin_id)


async def update_agent(
    db: AsyncSession, agent_id: uuid.UUID, changes: AgentUpdateInput
) -> AgentDetail:
    agent = await _agent_or_error(db, agent_id)
    current_draft = await draft(db, agent)

    for key in ("name", "description"):
        value = getattr(changes, key)
        if value is not None:
            setattr(agent, key, value)
    if changes.private_conversations is not None:
        agent.private_conversations = changes.private_conversations
    for key in ("prompt", "model", "temperature", "max_tokens", "step_cap"):
        value = getattr(changes, key)
        if value is not None:
            setattr(current_draft, key, value)

    if changes.tools is not None:
        await db.execute(
            delete(AgentTool).where(AgentTool.agent_version_id == current_draft.id)
        )
        for tool in changes.tools:
            db.add(
                AgentTool(
                    agent_version_id=current_draft.id,
                    name=str(tool.get("name") or ""),
                    kind=str(tool.get("kind") or "builtin"),
                    config=dict(tool.get("config") or {}),
                )
            )
    if changes.knowledge_bases is not None:
        await db.execute(
            delete(AgentKnowledgeBase).where(
                AgentKnowledgeBase.agent_version_id == current_draft.id
            )
        )
        for scope in changes.knowledge_bases:
            db.add(
                AgentKnowledgeBase(
                    agent_version_id=current_draft.id,
                    knowledge_base_id=scope["knowledge_base_id"],
                    category_id=scope.get("category_id"),
                )
            )

    # Attaching sources turns the search tool on, unless the caller sent an
    # explicit tools list. The Knowledge tab must not leave the agent blind.
    if changes.knowledge_bases and changes.tools is None:
        has_search = await db.scalar(
            select(AgentTool.id).where(
                AgentTool.agent_version_id == current_draft.id,
                AgentTool.name == "search_knowledge_base",
            )
        )
        if has_search is None:
            db.add(
                AgentTool(
                    agent_version_id=current_draft.id,
                    name="search_knowledge_base",
                    kind="builtin",
                    config={},
                )
            )

    await db.commit()
    await db.refresh(agent)
    return await detail(db, agent)


async def restore_version(
    db: AsyncSession,
    agent_id: uuid.UUID,
    version_id: uuid.UUID,
    *,
    publish: bool,
    admin_id: uuid.UUID,
) -> AgentDetail:
    agent = await _agent_or_error(db, agent_id)
    source = await db.get(AgentVersion, version_id)
    if source is None or source.agent_id != agent.id:
        raise AgentError("version_not_found", "Agent version not found.")
    current_draft = await draft(db, agent)
    if source.id != current_draft.id:
        await apply_version(db, current_draft, source)
    if publish:
        await publish_version(db, agent, current_draft, admin_id)
    await db.commit()
    await db.refresh(agent)
    if publish:
        clear_agent_cache(agent.id)
    return await detail(db, agent)


async def publish_agent(
    db: AsyncSession, agent_id: uuid.UUID, admin_id: uuid.UUID
) -> AgentDetail:
    agent = await _agent_or_error(db, agent_id)
    current_draft = await draft(db, agent)
    await publish_version(db, agent, current_draft, admin_id)
    await db.commit()
    await db.refresh(agent)
    clear_agent_cache(agent.id)
    return await detail(db, agent)


async def archive_agent(db: AsyncSession, agent_id: uuid.UUID) -> AgentDetail:
    agent = await _agent_or_error(db, agent_id)
    agent.status = "archived"
    await db.commit()
    await db.refresh(agent)
    clear_agent_cache(agent_id)
    return await detail(db, agent)


async def restore_agent(db: AsyncSession, agent_id: uuid.UUID) -> AgentDetail:
    agent = await _agent_or_error(db, agent_id)
    agent.status = "published" if agent.published_version_id else "draft"
    await db.commit()
    await db.refresh(agent)
    clear_agent_cache(agent_id)
    return await detail(db, agent)


async def delete_agent(db: AsyncSession, agent_id: uuid.UUID) -> None:
    agent = await _agent_or_error(db, agent_id)
    conversation_ids = list(
        await db.scalars(select(Conversation.id).where(Conversation.agent_id == agent.id))
    )
    await db.delete(agent)
    await db.commit()
    clear_agent_cache(agent_id)
    await clear_threads(conversation_ids)


async def ensure_published_version(
    db: AsyncSession,
    agent: Agent,
    *,
    admin_id: uuid.UUID | None,
    default_prompt: str,
) -> AgentVersion:
    """Repair an agent that has no usable published version.

    This is for idempotent bootstrap seeds, not for admin edits. It keeps a
    published version that exists, fills a blank prompt, and marks an agent
    that has a published version as published unless an admin archived it.
    """
    versions = list(
        (
            await db.scalars(
                select(AgentVersion)
                .where(AgentVersion.agent_id == agent.id)
                .order_by(AgentVersion.version)
            )
        ).all()
    )
    published: AgentVersion | None = None
    if agent.published_version_id is not None:
        published = next(
            (row for row in versions if row.id == agent.published_version_id), None
        )
    if published is None:
        published = next(
            (row for row in versions if row.published_at is not None), None
        )
    if published is None:
        if versions:
            published = versions[0]
            if not published.prompt.strip():
                published.prompt = default_prompt
            published.published_at = published.published_at or datetime.now(UTC)
        else:
            published = await add_version(
                db,
                agent,
                created_by=admin_id,
                values=AgentVersionInput(prompt=default_prompt, model=""),
                published_at=datetime.now(UTC),
            )
    elif not published.prompt.strip():
        published.prompt = default_prompt
    agent.published_version_id = published.id
    if agent.status != "archived":
        agent.status = "published"
    await db.flush()
    return published


async def ensure_tool(
    db: AsyncSession, version_id: uuid.UUID, tool: AgentToolSpec
) -> None:
    exists = await db.scalar(
        select(AgentTool.id).where(
            AgentTool.agent_version_id == version_id,
            AgentTool.name == tool.name,
        )
    )
    if exists is None:
        db.add(
            AgentTool(
                agent_version_id=version_id,
                name=tool.name,
                kind=tool.kind,
                config=dict(tool.config),
            )
        )


async def ensure_scope(
    db: AsyncSession,
    version_id: uuid.UUID,
    *,
    knowledge_base_id: uuid.UUID,
    category_id: uuid.UUID | None = None,
) -> None:
    exists = await db.scalar(
        select(AgentKnowledgeBase.id).where(
            AgentKnowledgeBase.agent_version_id == version_id,
            AgentKnowledgeBase.knowledge_base_id == knowledge_base_id,
        )
    )
    if exists is None:
        db.add(
            AgentKnowledgeBase(
                agent_version_id=version_id,
                knowledge_base_id=knowledge_base_id,
                category_id=category_id,
            )
        )
