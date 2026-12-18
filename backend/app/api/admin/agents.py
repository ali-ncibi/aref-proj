from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.schemas import (
    AgentCreate,
    AgentDetail,
    AgentOut,
    AgentUpdate,
    AgentVersionRestore,
    PlaygroundRequest,
    PlaygroundResult,
    QuotaOut,
    RunOut,
)
from app.services import agents as agent_service
from app.services.playground import agent_quota, agent_runs, run_playground

router = APIRouter(prefix="/agents")


@router.get("", response_model=list[AgentOut])


async def list_agents(admin: AdminUser, db: DbSession) -> list[AgentOut]:
    return await agent_service.list_agents(db)


@router.post("", response_model=AgentDetail, status_code=201)


async def create_agent(
    body: AgentCreate, admin: AdminUser, db: DbSession
) -> AgentDetail:
    return await agent_service.create_agent(
        db,
        name=body.name,
        description=body.description,
        created_by=admin.id,
    )


@router.get("/{agent_id}", response_model=AgentDetail)


async def get_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    return await agent_service.get_agent(db, agent_id)


@router.patch("/{agent_id}", response_model=AgentDetail)


async def update_agent(
    agent_id: uuid.UUID, body: AgentUpdate, admin: AdminUser, db: DbSession
) -> AgentDetail:
    return await agent_service.update_agent(
        db,
        agent_id,
        agent_service.AgentUpdateInput(**body.model_dump()),
    )


@router.post(
    "/{agent_id}/versions/{version_id}/restore",
    response_model=AgentDetail,
)


async def restore_version(
    agent_id: uuid.UUID,
    version_id: uuid.UUID,
    body: AgentVersionRestore,
    admin: AdminUser,
    db: DbSession,
) -> AgentDetail:
    return await agent_service.restore_version(
        db,
        agent_id,
        version_id,
        publish=body.publish,
        admin_id=admin.id,
    )


@router.post("/{agent_id}/publish", response_model=AgentDetail)


async def publish_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    return await agent_service.publish_agent(db, agent_id, admin.id)


@router.post("/{agent_id}/playground", response_model=PlaygroundResult)


async def playground(
    agent_id: uuid.UUID, body: PlaygroundRequest, admin: AdminUser, db: DbSession
) -> PlaygroundResult:
    agent, current_draft = await agent_service.get_draft(db, agent_id)
    return await run_playground(db, agent, current_draft, body, admin)


@router.get("/{agent_id}/quota", response_model=QuotaOut)


async def agent_quota_route(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> QuotaOut:
    """The admin's own usage for this agent, shown in the playground."""
    await agent_service.get_agent(db, agent_id)
    return await agent_quota(db, admin.id, agent_id)


@router.get("/{agent_id}/runs", response_model=list[RunOut])


async def agent_runs_route(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> list[RunOut]:
    await agent_service.get_agent(db, agent_id)
    return await agent_runs(db, agent_id)


@router.post("/{agent_id}/archive", response_model=AgentDetail)


async def archive_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    return await agent_service.archive_agent(db, agent_id)


@router.post("/{agent_id}/restore", response_model=AgentDetail)


async def restore_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    return await agent_service.restore_agent(db, agent_id)


@router.delete("/{agent_id}", status_code=204)


async def delete_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> None:
    await agent_service.delete_agent(db, agent_id)
