"""Agent writes: create, update, publish, archive, delete."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models.agents import Agent, AgentKnowledgeBase, AgentTool, AgentVersion
from app.data.models.conversations import Conversation
from app.schemas.agents import AgentDetail
from app.services.agents.common import (
    AgentError,
    AgentUpdateInput,
    AgentVersionInput,
    _agent_or_error,
    add_version,
    copy_tools_and_scopes,
    draft,
)
from app.services.agents.queries import detail
from app.services.tenant_limits import TenantLimitReached, check_agent_room
from app.services.threads import clear_agent_cache, clear_threads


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


async def apply_version(db: AsyncSession, target: AgentVersion, source: AgentVersion) -> None:
    """Copy one version's full configuration into the editable draft."""
    target.prompt = source.prompt
    target.model = source.model
    target.temperature = source.temperature
    target.max_tokens = source.max_tokens
    target.step_cap = source.step_cap
    await db.flush()
    await db.execute(delete(AgentTool).where(AgentTool.agent_version_id == target.id))
    await db.execute(
        delete(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_version_id == target.id)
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
        await db.execute(delete(AgentTool).where(AgentTool.agent_version_id == current_draft.id))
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


async def publish_agent(db: AsyncSession, agent_id: uuid.UUID, admin_id: uuid.UUID) -> AgentDetail:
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
