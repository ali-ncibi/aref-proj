from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tools.base import ToolContext
from app.agents.tools.calculator import build_calculator_tool
from app.agents.tools.rag import build_rag_tool
from app.agents.tools.read_url import build_read_url_tool
from app.agents.tools.web_search import build_web_search_tool
from app.core.config import settings
from app.db.models import AgentTool, AgentVersion, McpServer, McpTool
from app.llm.gateway import LLMGateway
from app.llm.vendors import snapshot_provider
from app.services.mcp import load_tools

log = logging.getLogger(__name__)


def guard_mcp_tool(tool: BaseTool, ctx: ToolContext) -> BaseTool:
    """Cap MCP calls per run and return the saved answer for an exact repeat."""

    async def call(**kwargs: Any) -> str:
        key = ctx.call_key(kwargs)
        cached = ctx.cached_call(tool.name, key)
        if cached is not None:
            return cached
        if ctx.cap_reached("mcp", settings.mcp_max_calls):
            return (
                "The MCP tool limit for this run is reached. Do not call any MCP tool "
                "again. Answer from the results you have, or say that you cannot find "
                "the answer."
            )

        ctx.use_call("mcp")
        result = await tool.ainvoke(kwargs)
        text = result if isinstance(result, str) else json.dumps(result, default=str)
        ctx.save_call(tool.name, key, text)
        return text

    schema = getattr(tool, "args_schema", None) or {
        "type": "object",
        "properties": {},
    }
    return StructuredTool.from_function(
        coroutine=call,
        name=tool.name,
        description=tool.description or "",
        args_schema=schema,
    )


async def _load_mcp_tools(
    db: AsyncSession, declared: list[AgentTool], ctx: ToolContext
) -> dict[str, BaseTool]:
    """Connect once per server and keep only the tools the agent selected."""
    selected: dict[str, set[str]] = {}
    for row in declared:
        server_id = str((row.config or {}).get("server_id") or "")
        if row.kind != "mcp" or not server_id:
            continue
        selected.setdefault(server_id, set()).add(row.name)
    if not selected:
        return {}

    server_ids = []
    for value in selected:
        try:
            server_ids.append(uuid.UUID(value))
        except ValueError:
            continue
    servers = (await db.scalars(select(McpServer).where(McpServer.id.in_(server_ids)))).all()
    enabled = (await db.scalars(select(McpTool).where(McpTool.enabled.is_(True)))).all()
    enabled_names = {(str(tool.server_id), tool.name) for tool in enabled}

    tools: dict[str, BaseTool] = {}
    for server in servers:
        wanted = {
            name
            for name in selected.get(str(server.id), set())
            if (str(server.id), name) in enabled_names
        }
        if not wanted:
            continue
        try:
            loaded = await load_tools(server)
        except Exception as exc:  # a broken server must not stop the chat
            log.warning("MCP server %s unavailable: %s", server.name, exc)
            continue
        for tool in loaded:
            if tool.name in wanted:
                tools[tool.name] = guard_mcp_tool(tool, ctx)
    return tools


async def build_tools(
    *,
    db: AsyncSession,
    version: AgentVersion,
    ctx: ToolContext,
    gateway: LLMGateway,
) -> dict[str, BaseTool]:
    """Build the tools for one run and close over the trusted scope."""

    declared = (
        await db.scalars(select(AgentTool).where(AgentTool.agent_version_id == version.id))
    ).all()
    tools: dict[str, BaseTool] = {}
    declared_names = {row.name for row in declared}

    # Knowledge search is a declared tool too: the Knowledge tab chooses the
    # scopes, and this switch decides whether the model can call it.
    if "search_knowledge_base" in declared_names and ctx.scopes:
        reranker = snapshot_provider(await gateway.provider_row("reranker"))
        tools["search_knowledge_base"] = build_rag_tool(ctx, reranker)

    if "web_search" in declared_names:
        provider = snapshot_provider(await gateway.provider_row("web_search"))
        tools["web_search"] = build_web_search_tool(ctx, provider)

    if "calculator" in declared_names:
        tools["calculator"] = build_calculator_tool()

    if "read_url" in declared_names:
        tools["read_url"] = build_read_url_tool(ctx)

    tools.update(await _load_mcp_tools(db, list(declared), ctx))
    return tools
