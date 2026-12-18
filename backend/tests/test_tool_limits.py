from __future__ import annotations

import uuid
from typing import Any

from langchain_core.tools import StructuredTool

import app.agents.tools.read_url as read_url_module
import app.agents.tools.web_search as web_search_module
from app.agents.registry import guard_mcp_tool
from app.agents.tools.base import ToolContext
from app.agents.tools.read_url import build_read_url_tool
from app.agents.tools.web_search import build_web_search_tool
from app.core.config import settings


def make_ctx() -> ToolContext:
    async def embed(_text: str) -> list[float]:
        return [0.0]

    async def no_session():  # pragma: no cover - never used by these tools
        raise AssertionError("no database needed")

    return ToolContext(
        user_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        scopes=[],
        session_factory=no_session,  # type: ignore[arg-type]
        embed=embed,
    )


async def test_web_search_has_a_per_run_limit(monkeypatch: Any) -> None:
    calls: list[str] = []

    async def fake_search(
        provider: Any, query: str, max_results: int = 5
    ) -> list[dict[str, str]]:
        calls.append(query)
        return [{"title": "T", "url": "https://example.com", "content": "C"}]

    monkeypatch.setattr(web_search_module, "run_web_search", fake_search)
    monkeypatch.setattr(settings, "web_search_max_searches", 2)
    tool = build_web_search_tool(make_ctx(), None)

    assert "https://example.com" in await tool.ainvoke({"query": "one"})
    assert "https://example.com" in await tool.ainvoke({"query": "two"})
    blocked = await tool.ainvoke({"query": "three"})
    assert "web search limit for this run is reached" in blocked
    assert calls == ["one", "two"]


async def test_web_search_returns_the_saved_answer_for_the_same_call(
    monkeypatch: Any,
) -> None:
    calls: list[str] = []

    async def fake_search(
        provider: Any, query: str, max_results: int = 5
    ) -> list[dict[str, str]]:
        calls.append(query)
        return [{"title": "T", "url": "https://example.com", "content": "C"}]

    monkeypatch.setattr(web_search_module, "run_web_search", fake_search)
    monkeypatch.setattr(settings, "web_search_max_searches", 2)
    tool = build_web_search_tool(make_ctx(), None)

    first = await tool.ainvoke({"query": "Same  query"})
    repeat = await tool.ainvoke({"query": "same query"})
    assert "already made in this run" in repeat
    assert first in repeat
    assert calls == ["Same  query"]


async def test_read_url_has_a_per_run_limit(monkeypatch: Any) -> None:
    calls: list[str] = []

    async def fake_read(url: str) -> str:
        calls.append(url)
        return f"title\n{url}"

    monkeypatch.setattr(read_url_module, "read_page", fake_read)
    monkeypatch.setattr(settings, "read_url_max_reads", 2)
    tool = build_read_url_tool(make_ctx())

    await tool.ainvoke({"url": "https://a.example"})
    await tool.ainvoke({"url": "https://b.example"})
    blocked = await tool.ainvoke({"url": "https://c.example"})
    assert "page read limit for this run is reached" in blocked
    assert calls == ["https://a.example", "https://b.example"]


async def test_read_url_does_not_fetch_the_same_url_twice(monkeypatch: Any) -> None:
    calls: list[str] = []

    async def fake_read(url: str) -> str:
        calls.append(url)
        return "page text"

    monkeypatch.setattr(read_url_module, "read_page", fake_read)
    monkeypatch.setattr(settings, "read_url_max_reads", 2)
    tool = build_read_url_tool(make_ctx())

    first = await tool.ainvoke({"url": "https://a.example"})
    repeat = await tool.ainvoke({"url": " https://a.example "})
    assert "already made in this run" in repeat
    assert first in repeat
    assert calls == ["https://a.example"]


def make_mcp_tool(calls: list[dict[str, Any]]) -> StructuredTool:
    async def call(**kwargs: Any) -> str:
        calls.append(kwargs)
        return f"result {kwargs['value']}"

    return StructuredTool.from_function(
        coroutine=call,
        name="lookup",
        description="Look up one record.",
        args_schema={
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
        },
    )


async def test_mcp_tools_have_a_per_run_limit(monkeypatch: Any) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(settings, "mcp_max_calls", 2)
    tool = guard_mcp_tool(make_mcp_tool(calls), make_ctx())

    assert await tool.ainvoke({"value": "one"}) == "result one"
    assert await tool.ainvoke({"value": "two"}) == "result two"
    blocked = await tool.ainvoke({"value": "three"})
    assert "MCP tool limit for this run is reached" in blocked
    assert calls == [{"value": "one"}, {"value": "two"}]


async def test_mcp_tool_returns_the_saved_answer_for_the_same_call(
    monkeypatch: Any,
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(settings, "mcp_max_calls", 2)
    tool = guard_mcp_tool(make_mcp_tool(calls), make_ctx())

    first = await tool.ainvoke({"value": "one"})
    repeat = await tool.ainvoke({"value": "one"})
    assert "already made in this run" in repeat
    assert first in repeat
    assert calls == [{"value": "one"}]
