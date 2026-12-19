"""Admin use cases for MCP servers and their tool selections."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from langchain_core.tools import BaseTool
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.mcp_client import load_tools
from app.core.errors import DomainError
from app.data.models.agents import Agent, AgentTool, AgentVersion
from app.data.models.tools import McpServer, McpTool


class McpToolError(DomainError):
    """An MCP admin use case failed."""

    statuses = {"not_found": 404, "name_exists": 409, "in_use": 409}

    def __init__(
        self,
        code: str,
        message: str,
        *,
        agents: list[str] | None = None,
        tools: list[McpToolImpact] | None = None,
    ) -> None:
        super().__init__(code, message)
        self.agents = agents
        self.tools = tools

    def detail_extra(self) -> dict[str, object]:
        extra: dict[str, object] = {}
        if self.agents is not None:
            extra["agents"] = self.agents
        if self.tools is not None:
            extra["tools"] = [{"name": item.name, "agents": item.agents} for item in self.tools]
        return extra


@dataclass
class FetchedTool:
    name: str
    description: str
    input_schema: dict[str, Any]


def _tool_schema(tool: BaseTool) -> dict[str, Any]:
    schema = getattr(tool, "args_schema", None)
    if isinstance(schema, type) and hasattr(schema, "model_json_schema"):
        return schema.model_json_schema()
    args = getattr(tool, "args", None)
    return args if isinstance(args, dict) else {}


async def fetch_server_tools(server: McpServer) -> list[FetchedTool]:
    tools = await load_tools(server)
    return [
        FetchedTool(
            name=tool.name,
            description=tool.description or "",
            input_schema=_tool_schema(tool),
        )
        for tool in tools
    ]


@dataclass(frozen=True)
class McpToolImpact:
    name: str
    agents: list[str] = field(default_factory=list)


@dataclass
class McpToolView:
    id: uuid.UUID
    name: str
    description: str
    enabled: bool
    used_by: list[str]


@dataclass
class McpServerView:
    id: uuid.UUID
    name: str
    url: str
    transport: str
    headers: dict[str, str]
    last_error: str | None
    tools: list[McpToolView]
    used_by: list[str]


@dataclass
class McpRefreshResult:
    ok: bool
    detail: str = ""
    code: str | None = None
    removed: list[McpToolImpact] = field(default_factory=list)


@dataclass(frozen=True)
class BuiltinToolView:
    name: str
    label: str
    description: str


def builtin_tools() -> list[BuiltinToolView]:
    """The built-in tools every agent can select."""
    return [
        BuiltinToolView(
            name="search_knowledge_base",
            label="Knowledge Search",
            description="Searches the knowledge bases and categories attached to the agent.",
        ),
        BuiltinToolView(
            name="web_search",
            label="Web search",
            description="Searches the public web through the web search provider.",
        ),
        BuiltinToolView(
            name="calculator",
            label="Calculator",
            description="Does basic arithmetic with a safe parser. It does not run code.",
        ),
        BuiltinToolView(
            name="read_url",
            label="Read a web page",
            description=(
                "Reads the pages behind the URLs the user gives, or behind a link in the knowledge."
            ),
        ),
    ]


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


Usage = dict[tuple[uuid.UUID, str], set[str]]


async def _usage(db: AsyncSession) -> Usage:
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


def _out(server: McpServer, tools: list[McpTool], usage: Usage | None = None) -> McpServerView:
    usage = usage or {}
    return McpServerView(
        id=server.id,
        name=server.name,
        url=server.url,
        transport=server.transport,
        headers=server.headers or {},
        last_error=server.last_error,
        used_by=_server_agents(usage, server.id),
        tools=[
            McpToolView(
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
    db: AsyncSession, server_id: uuid.UUID, names: list[str] | None = None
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


async def _server_or_raise(db: AsyncSession, server_id: uuid.UUID) -> McpServer:
    server = await db.get(McpServer, server_id)
    if server is None:
        raise McpToolError("not_found", "MCP server not found.")
    return server


async def list_servers(db: AsyncSession) -> list[McpServerView]:
    servers = (await db.scalars(select(McpServer).order_by(McpServer.name))).all()
    tools = (await db.scalars(select(McpTool).order_by(McpTool.name))).all()
    grouped: dict[uuid.UUID, list[McpTool]] = {}
    for tool in tools:
        grouped.setdefault(tool.server_id, []).append(tool)
    usage = await _usage(db)
    return [_out(server, grouped.get(server.id, []), usage) for server in servers]


async def create_server(
    db: AsyncSession,
    *,
    name: str,
    url: str,
    transport: str,
    headers: dict[str, str],
) -> McpServerView:
    server = McpServer(
        name=name.strip(),
        url=url.strip(),
        transport=transport,
        headers=headers,
    )
    db.add(server)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise McpToolError("name_exists", "An MCP server with this name exists.") from exc
    await db.refresh(server)
    return _out(server, [])


async def update_server(
    db: AsyncSession, server_id: uuid.UUID, changes: dict[str, Any]
) -> McpServerView:
    server = await _server_or_raise(db, server_id)
    if changes.get("name") is not None:
        server.name = str(changes["name"]).strip()
    if changes.get("url") is not None:
        server.url = str(changes["url"]).strip()
    if changes.get("transport") is not None:
        server.transport = changes["transport"]
    if changes.get("headers") is not None:
        server.headers = changes["headers"]
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise McpToolError("name_exists", "An MCP server with this name exists.") from exc
    await db.refresh(server)
    tools = list((await db.scalars(select(McpTool).where(McpTool.server_id == server.id))).all())
    return _out(server, tools, await _usage(db))


async def delete_server(db: AsyncSession, server_id: uuid.UUID, *, force: bool = False) -> None:
    server = await _server_or_raise(db, server_id)
    agents = _server_agents(await _usage(db), server.id)
    if agents and not force:
        raise McpToolError(
            "in_use",
            "Agents use tools from this server: " + ", ".join(agents) + ".",
            agents=agents,
        )
    await _drop_agent_tools(db, server.id)
    await db.delete(server)
    await db.commit()


def _error_text(exc: Exception) -> str:
    inner = getattr(exc, "exceptions", None)
    if inner:
        return "; ".join(str(item) for item in inner)[:300]
    return str(exc)[:300]


async def refresh_server(
    db: AsyncSession, server_id: uuid.UUID, *, force: bool = False
) -> McpRefreshResult:
    server = await _server_or_raise(db, server_id)
    try:
        fetched = await fetch_server_tools(server)
    except Exception as exc:
        server.last_error = _error_text(exc)
        await db.commit()
        return McpRefreshResult(ok=False, detail=f"Could not connect: {server.last_error}")

    existing = {
        tool.name: tool
        for tool in (await db.scalars(select(McpTool).where(McpTool.server_id == server.id))).all()
    }
    fetched_names = {item.name for item in fetched}
    removed = [tool for name, tool in existing.items() if name not in fetched_names]
    impact = _impact(await _usage(db), server.id, removed)
    if impact and not force:
        names = ", ".join(item.name for item in impact)
        return McpRefreshResult(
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
    return McpRefreshResult(ok=True, detail=f"Found {len(fetched)} tools.")


async def select_tools(
    db: AsyncSession,
    server_id: uuid.UUID,
    names: set[str],
    *,
    force: bool = False,
) -> McpServerView:
    server = await _server_or_raise(db, server_id)
    tools = list((await db.scalars(select(McpTool).where(McpTool.server_id == server.id))).all())
    usage = await _usage(db)
    impact = _impact(usage, server.id, [t for t in tools if t.enabled and t.name not in names])
    if impact and not force:
        names_text = ", ".join(item.name for item in impact)
        raise McpToolError(
            "in_use",
            f"Agents still use these tools: {names_text}.",
            tools=impact,
        )
    for tool in tools:
        tool.enabled = tool.name in names
    await db.commit()
    return _out(server, tools, usage)
