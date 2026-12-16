from __future__ import annotations

import json
import logging
import uuid
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from app.agents.tools.base import SYSTEM_DEFAULT
from app.core.config import settings
from app.llm.errors import ProviderNotConfigured, RerankError

log = logging.getLogger(__name__)

_checkpointer: Any = None
_checkpointer_cm: Any = None
_compiled: dict[tuple[str, str], Any] = {}


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


async def init_checkpointer() -> None:
    """Create the Postgres saver for resumability. Falls back to memory in dev."""
    global _checkpointer, _checkpointer_cm
    if _checkpointer is not None:
        return
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        dsn = settings.database_url_sync.replace("+psycopg", "").replace("+asyncpg", "")
        cm = AsyncPostgresSaver.from_conn_string(dsn)
        saver = await cm.__aenter__()
        await saver.setup()
        _checkpointer = saver
        _checkpointer_cm = cm
        log.info("LangGraph checkpointer: postgres")
    except Exception as exc:  # pragma: no cover - depends on the database
        from langgraph.checkpoint.memory import InMemorySaver

        log.warning("Postgres checkpointer unavailable (%s); using memory", exc)
        _checkpointer = InMemorySaver()


async def close_checkpointer() -> None:
    global _checkpointer, _checkpointer_cm
    if _checkpointer_cm is not None:
        try:
            await _checkpointer_cm.__aexit__(None, None, None)
        except Exception:
            pass
    _checkpointer = None
    _checkpointer_cm = None
    _compiled.clear()


def _content_text(content: Any) -> str:
    """Providers may return content as text pieces. Send back one string."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return ""


def _normalize(messages: list[BaseMessage]) -> list[BaseMessage]:
    """Flatten list content: Mistral rejects an assistant content array with 422."""
    return [
        message.model_copy(update={"content": _content_text(message.content)})
        if isinstance(message.content, list)
        else message
        for message in messages
    ]


async def _agent_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    conf = config.get("configurable") or {}
    model = conf["model"]
    system_prompt = conf.get("system_prompt") or SYSTEM_DEFAULT
    messages = _normalize(list(state["messages"]))
    if not messages or not isinstance(messages[0], SystemMessage):
        messages = [SystemMessage(content=system_prompt)] + messages
    response = await model.ainvoke(messages, config=config)
    return {"messages": [response]}


async def _tools_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    conf = config.get("configurable") or {}
    tool_map = conf.get("tool_map") or {}
    last = state["messages"][-1]
    outputs: list[BaseMessage] = []
    for call in getattr(last, "tool_calls", None) or []:
        tool = tool_map.get(call.get("name", ""))
        if tool is None:
            outputs.append(
                ToolMessage(
                    content=f"Tool error: '{call.get('name')}' is not available for this user.",
                    tool_call_id=call.get("id", ""),
                    name=call.get("name", ""),
                )
            )
            continue
        try:
            result = await tool.ainvoke(call.get("args") or {})
            content = result if isinstance(result, str) else json.dumps(result, default=str)
        except (ProviderNotConfigured, RerankError):
            # A missing provider or a failed reranker fails the run at call time.
            raise
        except Exception as exc:
            log.warning("Tool %s failed: %s", call.get("name"), exc)
            content = f"Tool error: {exc}"
        outputs.append(
            ToolMessage(
                content=content,
                tool_call_id=call.get("id", ""),
                name=call.get("name", ""),
            )
        )
    return {"messages": outputs}


def _route(state: AgentState) -> str:
    last = state["messages"][-1] if state["messages"] else None
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools"
    return END


def build_graph(step_cap: int) -> Any:
    graph = StateGraph(AgentState)
    graph.add_node("agent", _agent_node)
    graph.add_node("tools", _tools_node)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", _route, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=_checkpointer)


async def get_graph(agent_id: uuid.UUID, version: int, step_cap: int) -> Any:
    """Compile once per agent version. Model and tools arrive per run through config."""
    key = (str(agent_id), str(version))
    cached = _compiled.get(key)
    if cached is None:
        if _checkpointer is None:
            await init_checkpointer()
        cached = build_graph(step_cap)
        _compiled[key] = cached
    return cached


def invalidate(agent_id: uuid.UUID) -> None:
    for key in [k for k in _compiled if k[0] == str(agent_id)]:
        _compiled.pop(key, None)
