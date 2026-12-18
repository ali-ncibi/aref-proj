from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Iterable
from typing import Annotated, Any, TypedDict

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)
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


def trim_old_tool_messages(
    messages: list[BaseMessage],
) -> tuple[list[BaseMessage], list[RemoveMessage]]:
    """Keep tool calls and tool results only for the current turn.

    A tool result can be long. Earlier turns keep their questions and answers,
    so the saved graph state stays small and the model gets clean history.
    """
    last_human = -1
    for index, message in enumerate(messages):
        if isinstance(message, HumanMessage):
            last_human = index
    if last_human <= 0:
        return list(messages), []

    kept: list[BaseMessage] = []
    removals: list[RemoveMessage] = []
    for index, message in enumerate(messages):
        is_tool_step = isinstance(message, ToolMessage) or (
            isinstance(message, AIMessage) and bool(message.tool_calls)
        )
        if index < last_human and is_tool_step:
            message_id = getattr(message, "id", None)
            if message_id:
                removals.append(RemoveMessage(id=message_id))
            continue
        kept.append(message)
    return kept, removals


async def _agent_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    conf = config.get("configurable") or {}
    model = conf["model"]
    system_prompt = conf.get("system_prompt") or SYSTEM_DEFAULT
    kept, removals = trim_old_tool_messages(list(state["messages"]))
    messages = _normalize(kept)
    # A resumed thread keeps its old system message. Replace it, because the
    # organization and language rule can change between turns.
    if messages and isinstance(messages[0], SystemMessage):
        messages = messages[1:]
    messages = [SystemMessage(content=system_prompt), *messages]
    response = await model.ainvoke(messages, config=config)
    return {"messages": [*removals, response]}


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


def recursion_limit_for(step_cap: int) -> int:
    """The LangGraph step limit for a cap on model calls.

    One model call uses one agent step. If the model asks for tools, the
    tools step that follows it uses one more graph step.
    """
    return max(1, step_cap) * 2


def build_graph() -> Any:
    graph = StateGraph(AgentState)
    graph.add_node("agent", _agent_node)
    graph.add_node("tools", _tools_node)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", _route, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=_checkpointer)


async def get_graph(agent_id: uuid.UUID, version: int) -> Any:
    """Compile once per agent version. Model and tools arrive per run through config."""
    key = (str(agent_id), str(version))
    cached = _compiled.get(key)
    if cached is None:
        if _checkpointer is None:
            await init_checkpointer()
        cached = build_graph()
        _compiled[key] = cached
    return cached


def invalidate(agent_id: uuid.UUID) -> None:
    for key in [k for k in _compiled if k[0] == str(agent_id)]:
        _compiled.pop(key, None)


async def delete_thread(thread_id: uuid.UUID | str) -> None:
    """Remove the saved graph state of one thread, such as a deleted conversation."""
    if _checkpointer is None:
        await init_checkpointer()
    if _checkpointer is None:  # pragma: no cover - init always sets a saver
        return
    try:
        await _checkpointer.adelete_thread(str(thread_id))
    except Exception as exc:  # a failed cleanup must not break the delete
        log.warning("Could not delete saved graph state for %s: %s", thread_id, exc)


async def delete_threads(thread_ids: Iterable[uuid.UUID | str]) -> None:
    for thread_id in thread_ids:
        await delete_thread(thread_id)
