from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool

from app.db.models import McpServer


@dataclass
class FetchedTool:
    name: str
    description: str
    input_schema: dict[str, Any]


def _connection(server: McpServer) -> dict[str, Any]:
    transport = "streamable_http" if server.transport == "http" else "sse"
    connection: dict[str, Any] = {"url": server.url, "transport": transport}
    if server.headers:
        connection["headers"] = server.headers
    return connection


async def load_tools(server: McpServer) -> list[BaseTool]:
    """Connect to one MCP server and return its tools. Callers handle errors."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient({server.name: _connection(server)})
    async with asyncio.timeout(20):
        return list(await client.get_tools())


def _schema(tool: BaseTool) -> dict[str, Any]:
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
            input_schema=_schema(tool),
        )
        for tool in tools
    ]
