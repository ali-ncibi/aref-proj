from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError

from app.core.rbac import AdminUser, DbSession
from app.db.models import Agent, AgentTool, AgentVersion, McpServer, McpTool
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
from app.services.mcp import fetch_server_tools

router = APIRouter()

BUILTIN_TOOLS = [
    BuiltinToolOut(
        name="search_knowledge_base",
        label="Knowledge Search",
        description="Searches the knowledge bases and categories attached to the agent.",
    ),
    BuiltinToolOut(
        name="web_search",
        label="Web search",
        description="Searches the public web through the default search provider.",
    ),
    BuiltinToolOut(
        name="calculator",
        label="Calculator",
        description="Does basic arithmetic with a safe parser. It does not run code.",
    ),
    BuiltinToolOut(
        name="read_url",
        label="Read a web page",
        description=(
            "Reads the pages behind the URLs the user gives, or behind a link in the knowledge."
        ),
    ),
]


# Versions that new chats can run: each agent's draft or published version.
def _live_versions():
    return (
        select(AgentVersion.id)
        .join(Agent, Agent.id == AgentVersion.agent_id)
        .where(
            or_(
                AgentVersion.published_at.is_(None),
                AgentVersion.id == Agent.published_version_id,
            )
        )
    )


# (server id, tool name) -> names of agents that select the tool.
Usage = dict[tuple[uuid.UUID, str], set[str]]


async def _usage(db) -> Usage:
    """Read which agents select each MCP tool."""
    rows = (
        await db.execute(
            select(AgentTool.name, AgentTool.config, Agent.name)
            .join(AgentVersion, AgentVersion.id == AgentTool.agent_version_id)
            .join(Agent, Agent.id == AgentVersion.agent_id)
            .where(AgentTool.kind == "mcp", AgentTool.agent_version_id.in_(_live_versions()))
        )
    ).all()
    usage: Usage = {}
    for tool_name, config, agent_name in rows:
        try:
            key = (uuid.UUID(str((config or {}).get("server_id") or "")), tool_name)
        except ValueError:
            continue
        usage.setdefault(key, set()).add(agent_name)
    return usage


def _server_agents(usage: Usage, server_id: uuid.UUID) -> list[str]:
    agents: set[str] = set()
    for (owner_id, _), names in usage.items():
        if owner_id == server_id:
            agents |= names
    return sorted(agents)


def _impact(usage: Usage, server_id: uuid.UUID, tools: list[McpTool]) -> list[McpToolImpact]:
    return [
        McpToolImpact(name=tool.name, agents=sorted(usage[(server_id, tool.name)]))
        for tool in tools
        if usage.get((server_id, tool.name))
    ]


def _out(server: McpServer, tools: list[McpTool], usage: Usage | None = None) -> McpServerOut:
    usage = usage or {}
    return McpServerOut(
        id=server.id,
        name=server.name,
        url=server.url,
        transport=server.transport,
        headers=server.headers or {},
        last_error=server.last_error,
        used_by=_server_agents(usage, server.id),
        tools=[
            McpToolOut(
                id=tool.id,
                name=tool.name,
                description=tool.description,
                enabled=tool.enabled,
                used_by=sorted(usage.get((server.id, tool.name), set())),
            )
            for tool in tools
        ],
    )


async def _drop_agent_tools(
    db, server_id: uuid.UUID, names: list[str] | None = None
) -> None:
    """Remove an agent's MCP tool selections for one server.

    With names, only those tools are dropped; without them, all tools.
    """
    stmt = delete(AgentTool).where(
        AgentTool.kind == "mcp",
        AgentTool.agent_version_id.in_(_live_versions()),
        AgentTool.config["server_id"].astext == str(server_id),
    )
    if names is not None:
        stmt = stmt.where(AgentTool.name.in_(names))
    await db.execute(stmt)


async def _server_or_404(db, server_id: uuid.UUID) -> McpServer:
    server = await db.get(McpServer, server_id)
    if server is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "MCP server not found."},
        )
    return server


@router.get("/tools", response_model=ToolCatalog)
async def tool_catalog(admin: AdminUser, db: DbSession) -> ToolCatalog:
    servers = (await db.scalars(select(McpServer).order_by(McpServer.name))).all()
    tools = (await db.scalars(select(McpTool).order_by(McpTool.name))).all()
    grouped: dict[uuid.UUID, list[McpTool]] = {}
    for tool in tools:
        grouped.setdefault(tool.server_id, []).append(tool)
    usage = await _usage(db)
    return ToolCatalog(
        builtin=BUILTIN_TOOLS,
        servers=[_out(server, grouped.get(server.id, []), usage) for server in servers],
    )


@router.post("/mcp-servers", response_model=McpServerOut, status_code=201)
async def create_mcp_server(
    body: McpServerCreate, admin: AdminUser, db: DbSession
) -> McpServerOut:
    server = McpServer(
        name=body.name.strip(),
        url=body.url.strip(),
        transport=body.transport,
        headers=body.headers,
    )
    db.add(server)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "name_exists", "message": "An MCP server with this name exists."},
        ) from exc
    await db.refresh(server)
    return _out(server, [])


@router.patch("/mcp-servers/{server_id}", response_model=McpServerOut)
async def update_mcp_server(
    server_id: uuid.UUID, body: McpServerUpdate, admin: AdminUser, db: DbSession
) -> McpServerOut:
    server = await _server_or_404(db, server_id)
    if body.name is not None:
        server.name = body.name.strip()
    if body.url is not None:
        server.url = body.url.strip()
    if body.transport is not None:
        server.transport = body.transport
    if body.headers is not None:
        server.headers = body.headers
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "name_exists", "message": "An MCP server with this name exists."},
        ) from exc
    await db.refresh(server)
    tools = (await db.scalars(select(McpTool).where(McpTool.server_id == server.id))).all()
    return _out(server, list(tools), await _usage(db))


@router.delete("/mcp-servers/{server_id}", status_code=204)
async def delete_mcp_server(
    server_id: uuid.UUID, admin: AdminUser, db: DbSession, force: bool = False
) -> None:
    server = await _server_or_404(db, server_id)
    agents = _server_agents(await _usage(db), server.id)
    if agents and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "in_use",
                "message": "Agents use tools from this server: " + ", ".join(agents) + ".",
                "agents": agents,
            },
        )
    # Drop the selections too, so no agent points at the removed server.
    await _drop_agent_tools(db, server.id)
    await db.delete(server)
    await db.commit()


def _error_text(exc: Exception) -> str:
    inner = getattr(exc, "exceptions", None)
    if inner:
        return "; ".join(str(item) for item in inner)[:300]
    return str(exc)[:300]


@router.post("/mcp-servers/{server_id}/refresh", response_model=McpRefreshOut)
async def refresh_mcp_server(
    server_id: uuid.UUID, admin: AdminUser, db: DbSession, force: bool = False
) -> McpRefreshOut:
    server = await _server_or_404(db, server_id)
    try:
        fetched = await fetch_server_tools(server)
    except Exception as exc:
        server.last_error = _error_text(exc)
        await db.commit()
        return McpRefreshOut(ok=False, detail=f"Could not connect: {server.last_error}")

    existing = {
        tool.name: tool
        for tool in (
            await db.scalars(select(McpTool).where(McpTool.server_id == server.id))
        ).all()
    }
    fetched_names = {item.name for item in fetched}
    removed = [tool for name, tool in existing.items() if name not in fetched_names]
    impact = _impact(await _usage(db), server.id, removed)
    if impact and not force:
        names = ", ".join(item.name for item in impact)
        return McpRefreshOut(
            ok=False,
            code="in_use",
            detail=f"Refresh would remove tools that agents still use: {names}.",
            removed=impact,
        )
    for item in fetched:
        tool = existing.get(item.name)
        if tool is None:
            db.add(McpTool(server_id=server.id, name=item.name, enabled=False))
            continue
        tool.description = item.description
        tool.input_schema = item.input_schema
    for tool in removed:
        await db.delete(tool)
    if removed:
        await _drop_agent_tools(db, server.id, [tool.name for tool in removed])
    server.last_error = None
    await db.commit()
    return McpRefreshOut(ok=True, detail=f"Found {len(fetched)} tools.")


@router.patch("/mcp-servers/{server_id}/tools", response_model=McpServerOut)
async def select_mcp_tools(
    server_id: uuid.UUID,
    body: McpToolSelection,
    admin: AdminUser,
    db: DbSession,
    force: bool = False,
) -> McpServerOut:
    server = await _server_or_404(db, server_id)
    names = set(body.names)
    tools = (await db.scalars(select(McpTool).where(McpTool.server_id == server.id))).all()
    usage = await _usage(db)
    impact = _impact(usage, server.id, [t for t in tools if t.enabled and t.name not in names])
    if impact and not force:
        names_text = ", ".join(item.name for item in impact)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "in_use",
                "message": f"Agents still use these tools: {names_text}.",
                "tools": [item.model_dump() for item in impact],
            },
        )
    for tool in tools:
        tool.enabled = tool.name in names
    await db.commit()
    return _out(server, list(tools), usage)
