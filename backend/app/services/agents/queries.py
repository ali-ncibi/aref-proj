"""Read-side agent use cases: detail views and listings."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models.agents import Agent, AgentKnowledgeBase, AgentTool, AgentVersion
from app.schemas.agents import AgentDetail, AgentOut, AgentToolOut, AgentVersionOut, KbScope
from app.services.agents.common import _agent_or_error, draft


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


async def get_agent(db: AsyncSession, agent_id: uuid.UUID) -> AgentDetail:
    agent = await _agent_or_error(db, agent_id)
    return await detail(db, agent)
