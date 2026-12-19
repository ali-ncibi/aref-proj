"""MCP client connection shared by the agent runtime and admin tools."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from langchain_core.tools import BaseTool

from app.data.models.tools import McpServer

if TYPE_CHECKING:
    from langchain_mcp_adapters.sessions import (
        Connection,
        SSEConnection,
        StreamableHttpConnection,
    )


def _connection(server: McpServer) -> Connection:
    if server.transport == "http":
        http_connection: StreamableHttpConnection = {
            "transport": "streamable_http",
            "url": server.url,
        }
        if server.headers:
            http_connection["headers"] = server.headers
        return http_connection
    sse_connection: SSEConnection = {"transport": "sse", "url": server.url}
    if server.headers:
        sse_connection["headers"] = server.headers
    return sse_connection


async def load_tools(server: McpServer) -> list[BaseTool]:
    """Connect to one MCP server and return its tools. Callers handle errors."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient({server.name: _connection(server)})
    async with asyncio.timeout(20):
        return list(await client.get_tools())
