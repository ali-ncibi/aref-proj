from __future__ import annotations

import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

import app.agents.graph as graph_module
from app.agents.graph import _agent_node, build_graph, delete_thread, trim_old_tool_messages


def test_old_tool_messages_are_removed_and_answers_stay() -> None:
    messages = [
        HumanMessage(content="q1", id="h1"),
        AIMessage(
            content="",
            tool_calls=[{"name": "search", "args": {}, "id": "c1"}],
            id="call1",
        ),
        ToolMessage(content="long passage", tool_call_id="c1", id="tool1"),
        AIMessage(content="a1", id="ans1"),
        HumanMessage(content="q2", id="h2"),
        AIMessage(
            content="",
            tool_calls=[{"name": "search", "args": {}, "id": "c2"}],
            id="call2",
        ),
        ToolMessage(content="current passage", tool_call_id="c2", id="tool2"),
    ]
    kept, removals = trim_old_tool_messages(messages)
    assert [message.id for message in kept] == ["h1", "ans1", "h2", "call2", "tool2"]
    assert [getattr(item, "id", None) for item in removals] == ["call1", "tool1"]


def test_trim_keeps_the_current_turn_whole() -> None:
    messages = [
        HumanMessage(content="q1", id="h1"),
        AIMessage(
            content="",
            tool_calls=[{"name": "search", "args": {}, "id": "c1"}],
            id="call1",
        ),
        ToolMessage(content="passage", tool_call_id="c1", id="tool1"),
    ]
    kept, removals = trim_old_tool_messages(messages)
    assert [message.id for message in kept] == ["h1", "call1", "tool1"]
    assert removals == []


class _CaptureModel:
    def __init__(self) -> None:
        self.messages: list[Any] = []

    async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
        self.messages = list(messages)
        return AIMessage(content="answer", id="ans2")


async def test_agent_node_sends_clean_history_and_removes_old_tool_steps() -> None:
    model = _CaptureModel()
    state = {
        "messages": [
            SystemMessage(content="old system"),
            HumanMessage(content="q1", id="h1"),
            AIMessage(
                content="",
                tool_calls=[{"name": "search", "args": {}, "id": "c1"}],
                id="call1",
            ),
            ToolMessage(content="long passage", tool_call_id="c1", id="tool1"),
            AIMessage(content="a1", id="ans1"),
            HumanMessage(content="q2", id="h2"),
        ]
    }
    config = {
        "configurable": {
            "model": model,
            "system_prompt": "Organization: Current",
            "tool_map": {},
        }
    }
    update = await _agent_node(state, config)  # type: ignore[arg-type]
    assert [message.type for message in model.messages] == ["system", "human", "ai", "human"]
    assert all(not isinstance(message, ToolMessage) for message in model.messages)
    assert "long passage" not in str([message.content for message in model.messages])
    ids = [getattr(message, "id", None) for message in update["messages"]]
    assert ids == ["call1", "tool1", "ans2"]


class _EchoTool:
    async def ainvoke(self, args: dict[str, Any]) -> str:
        return "hidden tool result"


class _ScriptedModel:
    def __init__(self, replies: list[AIMessage]) -> None:
        self.replies = list(replies)
        self.seen: list[list[Any]] = []

    async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
        self.seen.append(list(messages))
        return self.replies.pop(0)


async def test_graph_state_drops_old_tool_messages_across_turns(
    monkeypatch: Any,
) -> None:
    monkeypatch.setattr(graph_module, "_checkpointer", InMemorySaver())
    graph = build_graph()
    model = _ScriptedModel(
        [
            AIMessage(
                content="",
                tool_calls=[{"name": "echo", "args": {}, "id": "c1"}],
                id="call1",
            ),
            AIMessage(content="answer one", id="ans1"),
            AIMessage(content="answer two", id="ans2"),
        ]
    )
    config = {
        "configurable": {
            "thread_id": "thread-1",
            "model": model,
            "system_prompt": "Test prompt",
            "tool_map": {"echo": _EchoTool()},
        }
    }

    await graph.ainvoke({"messages": [HumanMessage(content="q1")]}, config=config)
    await graph.ainvoke({"messages": [HumanMessage(content="q2")]}, config=config)

    state = await graph.aget_state(config)
    types = [message.type for message in state.values["messages"]]
    assert types == ["human", "ai", "human", "ai"]
    assert all(not isinstance(message, ToolMessage) for message in state.values["messages"])
    assert "hidden tool result" not in str(
        [message.content for message in state.values["messages"]]
    )
    # The model did not see the old tool step on the second turn either.
    second_turn = model.seen[-1]
    assert [message.type for message in second_turn] == ["system", "human", "ai", "human"]


class _FakeCheckpointer:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def adelete_thread(self, thread_id: str) -> None:
        self.deleted.append(thread_id)


async def test_delete_thread_removes_saved_state(monkeypatch: Any) -> None:
    saver = _FakeCheckpointer()
    monkeypatch.setattr(graph_module, "_checkpointer", saver)
    conversation_id = uuid.uuid4()
    await delete_thread(conversation_id)
    assert saver.deleted == [str(conversation_id)]


async def test_delete_thread_does_not_fail_the_delete_on_error(
    monkeypatch: Any,
) -> None:
    class BrokenSaver:
        async def adelete_thread(self, thread_id: str) -> None:
            raise RuntimeError("checkpoint database busy")

    monkeypatch.setattr(graph_module, "_checkpointer", BrokenSaver())
    await delete_thread(uuid.uuid4())
