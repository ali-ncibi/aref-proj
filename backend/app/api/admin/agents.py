from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import delete, func, select

from app.agents.graph import delete_threads, invalidate
from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.db.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    AgentVersion,
    Conversation,
)
from app.schemas import (
    AgentCreate,
    AgentDetail,
    AgentOut,
    AgentToolOut,
    AgentUpdate,
    AgentVersionOut,
    AgentVersionRestore,
    KbScope,
    PlaygroundRequest,
    PlaygroundResult,
    QuotaOut,
    RunOut,
)
from app.services.playground import (
    PlaygroundError,
    agent_quota,
    agent_runs,
    run_playground,
)
from app.services.tenant_limits import TenantLimitReached, check_agent_room

router = APIRouter(prefix="/agents")


async def _agent_or_404(db, agent_id: uuid.UUID) -> Agent:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Agent not found."},
        )
    return agent


async def _copy_tools_and_scopes(
    db, source_id: uuid.UUID, target_id: uuid.UUID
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


async def _new_version(
    db, agent: Agent, base: AgentVersion | None, created_by: uuid.UUID | None
) -> AgentVersion:
    latest = await db.scalar(
        select(func.max(AgentVersion.version)).where(AgentVersion.agent_id == agent.id)
    )
    version = AgentVersion(
        agent_id=agent.id,
        version=int(latest or 0) + 1,
        prompt=base.prompt if base else "",
        model=base.model if base else "",
        temperature=base.temperature if base else settings.default_temperature,
        max_tokens=base.max_tokens if base else settings.max_output_tokens,
        step_cap=base.step_cap if base else settings.default_step_cap,
        created_by=created_by,
    )
    db.add(version)
    await db.flush()
    if base is not None:
        await _copy_tools_and_scopes(db, base.id, version.id)
    return version


async def _draft(db, agent: Agent) -> AgentVersion:
    draft = await db.scalar(
        select(AgentVersion)
        .where(AgentVersion.agent_id == agent.id, AgentVersion.published_at.is_(None))
        .order_by(AgentVersion.version.desc())
    )
    if draft is None:
        draft = await _new_version(db, agent, None, None)
    return draft


async def _detail(db, agent: Agent) -> AgentDetail:
    draft = await _draft(db, agent)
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
        draft_version_id=draft.id,
        prompt=draft.prompt,
        model=draft.model,
        temperature=draft.temperature,
        max_tokens=draft.max_tokens,
        step_cap=draft.step_cap,
        tools=version_tools.get(draft.id, []),
        knowledge_bases=version_scopes.get(draft.id, []),
        versions=versions,
    )


async def _apply_version(db, draft: AgentVersion, source: AgentVersion) -> None:
    """Copy one version's full configuration into the editable draft."""
    draft.prompt = source.prompt
    draft.model = source.model
    draft.temperature = source.temperature
    draft.max_tokens = source.max_tokens
    draft.step_cap = source.step_cap
    await db.flush()
    await db.execute(delete(AgentTool).where(AgentTool.agent_version_id == draft.id))
    await db.execute(
        delete(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_version_id == draft.id)
    )
    await _copy_tools_and_scopes(db, source.id, draft.id)


async def _publish_draft(
    db, agent: Agent, draft: AgentVersion, admin_id: uuid.UUID
) -> None:
    if not draft.prompt.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "empty_prompt", "message": "Add a system prompt before publishing."},
        )
    draft.published_at = datetime.now(UTC)
    agent.published_version_id = draft.id
    agent.status = "published"
    await _new_version(db, agent, draft, admin_id)


@router.get("", response_model=list[AgentOut])
async def list_agents(admin: AdminUser, db: DbSession) -> list[AgentOut]:
    rows = (await db.scalars(select(Agent).order_by(Agent.name))).all()
    return [AgentOut.model_validate(row) for row in rows]


@router.post("", response_model=AgentDetail, status_code=201)
async def create_agent(body: AgentCreate, admin: AdminUser, db: DbSession) -> AgentDetail:
    try:
        await check_agent_room(db)
    except TenantLimitReached as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "limit_reached", "message": exc.message},
        ) from exc
    agent = Agent(name=body.name, description=body.description, created_by=admin.id)
    db.add(agent)
    await db.flush()
    await _new_version(db, agent, None, admin.id)
    await db.commit()
    await db.refresh(agent)
    return await _detail(db, agent)


@router.get("/{agent_id}", response_model=AgentDetail)
async def get_agent(agent_id: uuid.UUID, admin: AdminUser, db: DbSession) -> AgentDetail:
    return await _detail(db, await _agent_or_404(db, agent_id))


@router.patch("/{agent_id}", response_model=AgentDetail)
async def update_agent(
    agent_id: uuid.UUID, body: AgentUpdate, admin: AdminUser, db: DbSession
) -> AgentDetail:
    agent = await _agent_or_404(db, agent_id)
    draft = await _draft(db, agent)

    for field in ("name", "description"):
        value = getattr(body, field)
        if value is not None:
            setattr(agent, field, value)
    if body.private_conversations is not None:
        agent.private_conversations = body.private_conversations
    for field in ("prompt", "model", "temperature", "max_tokens", "step_cap"):
        value = getattr(body, field)
        if value is not None:
            setattr(draft, field, value)

    if body.tools is not None:
        await db.execute(delete(AgentTool).where(AgentTool.agent_version_id == draft.id))
        for tool in body.tools:
            db.add(
                AgentTool(
                    agent_version_id=draft.id,
                    name=tool.name,
                    kind=tool.kind,
                    config=tool.config,
                )
            )
    if body.knowledge_bases is not None:
        await db.execute(
            delete(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_version_id == draft.id)
        )
        for scope in body.knowledge_bases:
            db.add(
                AgentKnowledgeBase(
                    agent_version_id=draft.id,
                    knowledge_base_id=scope.knowledge_base_id,
                    category_id=scope.category_id,
                )
            )

    # Attaching sources turns the search tool on, unless the caller sent an
    # explicit tools list. The Knowledge tab must not leave the agent blind.
    if body.knowledge_bases and body.tools is None:
        has_search = await db.scalar(
            select(AgentTool.id).where(
                AgentTool.agent_version_id == draft.id,
                AgentTool.name == "search_knowledge_base",
            )
        )
        if has_search is None:
            db.add(
                AgentTool(
                    agent_version_id=draft.id,
                    name="search_knowledge_base",
                    kind="builtin",
                    config={},
                )
            )

    await db.commit()
    await db.refresh(agent)
    return await _detail(db, agent)


@router.post("/{agent_id}/versions/{version_id}/restore", response_model=AgentDetail)
async def restore_version(
    agent_id: uuid.UUID,
    version_id: uuid.UUID,
    body: AgentVersionRestore,
    admin: AdminUser,
    db: DbSession,
) -> AgentDetail:
    agent = await _agent_or_404(db, agent_id)
    source = await db.get(AgentVersion, version_id)
    if source is None or source.agent_id != agent.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Agent version not found."},
        )
    draft = await _draft(db, agent)
    if source.id != draft.id:
        await _apply_version(db, draft, source)
    if body.publish:
        await _publish_draft(db, agent, draft, admin.id)
    await db.commit()
    await db.refresh(agent)
    if body.publish:
        invalidate(agent.id)
    return await _detail(db, agent)


@router.post("/{agent_id}/publish", response_model=AgentDetail)
async def publish_agent(agent_id: uuid.UUID, admin: AdminUser, db: DbSession) -> AgentDetail:
    agent = await _agent_or_404(db, agent_id)
    draft = await _draft(db, agent)
    await _publish_draft(db, agent, draft, admin.id)
    await db.commit()
    await db.refresh(agent)
    invalidate(agent.id)
    return await _detail(db, agent)


@router.post("/{agent_id}/playground", response_model=PlaygroundResult)
async def playground(
    agent_id: uuid.UUID, body: PlaygroundRequest, admin: AdminUser, db: DbSession
) -> PlaygroundResult:
    agent = await _agent_or_404(db, agent_id)
    draft = await _draft(db, agent)
    try:
        return await run_playground(db, agent, draft, body, admin)
    except PlaygroundError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/{agent_id}/quota", response_model=QuotaOut)
async def agent_quota_route(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> QuotaOut:
    """The admin's own usage for this agent, shown in the playground."""
    await _agent_or_404(db, agent_id)
    return await agent_quota(db, admin.id, agent_id)


@router.get("/{agent_id}/runs", response_model=list[RunOut])
async def agent_runs_route(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> list[RunOut]:
    await _agent_or_404(db, agent_id)
    return await agent_runs(db, agent_id)


@router.post("/{agent_id}/archive", response_model=AgentDetail)
async def archive_agent(agent_id: uuid.UUID, admin: AdminUser, db: DbSession) -> AgentDetail:
    agent = await _agent_or_404(db, agent_id)
    agent.status = "archived"
    await db.commit()
    await db.refresh(agent)
    invalidate(agent_id)
    return await _detail(db, agent)


@router.post("/{agent_id}/restore", response_model=AgentDetail)
async def restore_agent(agent_id: uuid.UUID, admin: AdminUser, db: DbSession) -> AgentDetail:
    agent = await _agent_or_404(db, agent_id)
    agent.status = "published" if agent.published_version_id else "draft"
    await db.commit()
    await db.refresh(agent)
    invalidate(agent_id)
    return await _detail(db, agent)


@router.delete("/{agent_id}", status_code=204)
async def delete_agent(agent_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    agent = await _agent_or_404(db, agent_id)
    conversation_ids = list(
        await db.scalars(select(Conversation.id).where(Conversation.agent_id == agent.id))
    )
    await db.delete(agent)
    await db.commit()
    invalidate(agent_id)
    await delete_threads(conversation_ids)
