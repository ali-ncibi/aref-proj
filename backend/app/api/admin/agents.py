from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.core.rbac import AdminUser, DbSession
from app.schemas import (
    AgentCreate,
    AgentUpdate,
    AgentVersionRestore,
    PlaygroundRequest,
)
from app.services import agents as agent_service
from app.services.agent_schemas import AgentDetail, AgentOut
from app.services.playground import (
    PlaygroundError,
    agent_quota,
    agent_runs,
    run_playground,
)
from app.services.playground_schemas import PlaygroundResult, QuotaOut, RunOut

router = APIRouter(prefix="/agents")

_NOT_FOUND_CODES = {"not_found", "version_not_found"}
_FORBIDDEN_CODES = {"limit_reached"}


def _error(exc: agent_service.AgentError) -> HTTPException:
    if exc.code in _NOT_FOUND_CODES:
        code = status.HTTP_404_NOT_FOUND
    elif exc.code in _FORBIDDEN_CODES:
        code = status.HTTP_403_FORBIDDEN
    else:
        code = status.HTTP_400_BAD_REQUEST
    return HTTPException(
        status_code=code,
        detail={"code": exc.code, "message": exc.message},
    )


def _playground_error(exc: PlaygroundError) -> HTTPException:
    code = (
        status.HTTP_403_FORBIDDEN
        if exc.code.startswith(("quota_", "limit_"))
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(
        status_code=code,
        detail={"code": exc.code, "message": exc.message},
    )


@router.get("", response_model=list[AgentOut])
async def list_agents(admin: AdminUser, db: DbSession) -> list[AgentOut]:
    return await agent_service.list_agents(db)


@router.post("", response_model=AgentDetail, status_code=201)
async def create_agent(
    body: AgentCreate, admin: AdminUser, db: DbSession
) -> AgentDetail:
    try:
        return await agent_service.create_agent(
            db,
            name=body.name,
            description=body.description,
            created_by=admin.id,
        )
    except agent_service.AgentError as exc:
        raise _error(exc) from exc


@router.get("/{agent_id}", response_model=AgentDetail)
async def get_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    try:
        return await agent_service.get_agent(db, agent_id)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc


@router.patch("/{agent_id}", response_model=AgentDetail)
async def update_agent(
    agent_id: uuid.UUID, body: AgentUpdate, admin: AdminUser, db: DbSession
) -> AgentDetail:
    try:
        return await agent_service.update_agent(
            db,
            agent_id,
            agent_service.AgentUpdateInput(**body.model_dump()),
        )
    except agent_service.AgentError as exc:
        raise _error(exc) from exc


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
    try:
        return await agent_service.restore_version(
            db,
            agent_id,
            version_id,
            publish=body.publish,
            admin_id=admin.id,
        )
    except agent_service.AgentError as exc:
        raise _error(exc) from exc


@router.post("/{agent_id}/publish", response_model=AgentDetail)
async def publish_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    try:
        return await agent_service.publish_agent(db, agent_id, admin.id)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc


@router.post("/{agent_id}/playground", response_model=PlaygroundResult)
async def playground(
    agent_id: uuid.UUID, body: PlaygroundRequest, admin: AdminUser, db: DbSession
) -> PlaygroundResult:
    try:
        agent, current_draft = await agent_service.get_draft(db, agent_id)
        return await run_playground(db, agent, current_draft, body, admin)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc
    except PlaygroundError as exc:
        raise _playground_error(exc) from exc


@router.get("/{agent_id}/quota", response_model=QuotaOut)
async def agent_quota_route(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> QuotaOut:
    """The admin's own usage for this agent, shown in the playground."""
    try:
        await agent_service.get_agent(db, agent_id)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc
    return await agent_quota(db, admin.id, agent_id)


@router.get("/{agent_id}/runs", response_model=list[RunOut])
async def agent_runs_route(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> list[RunOut]:
    try:
        await agent_service.get_agent(db, agent_id)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc
    return await agent_runs(db, agent_id)


@router.post("/{agent_id}/archive", response_model=AgentDetail)
async def archive_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    try:
        return await agent_service.archive_agent(db, agent_id)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc


@router.post("/{agent_id}/restore", response_model=AgentDetail)
async def restore_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AgentDetail:
    try:
        return await agent_service.restore_agent(db, agent_id)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc


@router.delete("/{agent_id}", status_code=204)
async def delete_agent(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> None:
    try:
        await agent_service.delete_agent(db, agent_id)
    except agent_service.AgentError as exc:
        raise _error(exc) from exc
