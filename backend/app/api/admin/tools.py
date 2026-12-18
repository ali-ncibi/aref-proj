from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.schemas import (
    BuiltinToolOut,
    McpRefreshOut,
    McpServerCreate,
    McpServerOut,
    McpServerUpdate,
    McpToolImpact,
    McpToolOut,
    McpToolSelection,
    ToolCatalog,
)
from app.services import mcp_tools as service

router = APIRouter()


def _impact_out(item: service.McpToolImpact) -> McpToolImpact:
    return McpToolImpact(name=item.name, agents=item.agents)


def _out(server: service.McpServerView) -> McpServerOut:
    return McpServerOut(
        id=server.id,
        name=server.name,
        url=server.url,
        transport=server.transport,
        headers=server.headers,
        last_error=server.last_error,
        used_by=server.used_by,
        tools=[
            McpToolOut(
                id=tool.id,
                name=tool.name,
                description=tool.description,
                enabled=tool.enabled,
                used_by=tool.used_by,
            )
            for tool in server.tools
        ],
    )


def _refresh_out(result: service.McpRefreshResult) -> McpRefreshOut:
    return McpRefreshOut(
        ok=result.ok,
        detail=result.detail,
        code=result.code,
        removed=[_impact_out(item) for item in result.removed],
    )


@router.get("/tools", response_model=ToolCatalog)


async def tool_catalog(admin: AdminUser, db: DbSession) -> ToolCatalog:
    servers = await service.list_servers(db)
    return ToolCatalog(
        builtin=[
            BuiltinToolOut(
                name=item.name, label=item.label, description=item.description
            )
            for item in service.builtin_tools()
        ],
        servers=[_out(server) for server in servers],
    )


@router.post("/mcp-servers", response_model=McpServerOut, status_code=201)


async def create_mcp_server(
    body: McpServerCreate, admin: AdminUser, db: DbSession
) -> McpServerOut:
    server = await service.create_server(
        db,
        name=body.name,
        url=body.url,
        transport=body.transport,
        headers=body.headers,
    )
    return _out(server)


@router.patch("/mcp-servers/{server_id}", response_model=McpServerOut)


async def update_mcp_server(
    server_id: uuid.UUID, body: McpServerUpdate, admin: AdminUser, db: DbSession
) -> McpServerOut:
    server = await service.update_server(
        db, server_id, body.model_dump(exclude_unset=True)
    )
    return _out(server)


@router.delete("/mcp-servers/{server_id}", status_code=204)


async def delete_mcp_server(
    server_id: uuid.UUID, admin: AdminUser, db: DbSession, force: bool = False
) -> None:
    await service.delete_server(db, server_id, force=force)


@router.post("/mcp-servers/{server_id}/refresh", response_model=McpRefreshOut)


async def refresh_mcp_server(
    server_id: uuid.UUID, admin: AdminUser, db: DbSession, force: bool = False
) -> McpRefreshOut:
    result = await service.refresh_server(db, server_id, force=force)
    return _refresh_out(result)


@router.patch("/mcp-servers/{server_id}/tools", response_model=McpServerOut)


async def select_mcp_tools(
    server_id: uuid.UUID,
    body: McpToolSelection,
    admin: AdminUser,
    db: DbSession,
    force: bool = False,
) -> McpServerOut:
    server = await service.select_tools(
        db, server_id, set(body.names), force=force
    )
    return _out(server)
