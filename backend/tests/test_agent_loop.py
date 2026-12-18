from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError

import app.agents.graph as graph_module
import app.agents.runner as runner_module
from app.agents.graph import build_graph, recursion_limit_for
from app.agents.runner import AgentRunner, RunOutcome


class _Tool:
    async def ainvoke(self, args: dict[str, Any]) -> str:
        return "document"


class _LoopModel:
    """Asks for a tool on every call, so the loop never ends by itself."""

    def __init__(self) -> None:
        self.calls = 0

    async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
        self.calls += 1
        return AIMessage(
            content="",
            tool_calls=[{"name": "search", "args": {}, "id": f"call-{self.calls}"}],
        )


class _AnswerOnLastCallModel:
    """Asks for a tool until the last allowed call, then gives the answer."""

    def __init__(self, answer_on: int) -> None:
        self.answer_on = answer_on
        self.calls = 0

    async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
        self.calls += 1
        if self.calls == self.answer_on:
            return AIMessage(content="final answer")
        return AIMessage(
            content="",
            tool_calls=[{"name": "search", "args": {}, "id": f"call-{self.calls}"}],
        )


def _config(model: Any, step_cap: int) -> dict[str, Any]:
    return {
        "configurable": {
            "model": model,
            "system_prompt": "Test prompt",
            "tool_map": {"search": _Tool()},
        },
        "recursion_limit": recursion_limit_for(step_cap),
    }


@pytest.mark.parametrize("step_cap", [1, 3, 5])
async def test_step_cap_is_the_maximum_number_of_model_calls(step_cap: int) -> None:
    graph = build_graph()
    model = _LoopModel()
    with pytest.raises(GraphRecursionError):
        await graph.ainvoke(
            {"messages": [HumanMessage(content="hi")]},
            config=_config(model, step_cap),
        )
    assert model.calls == step_cap


@pytest.mark.parametrize("step_cap", [1, 3])
async def test_final_answer_on_the_last_call_succeeds(step_cap: int) -> None:
    graph = build_graph()
    model = _AnswerOnLastCallModel(answer_on=step_cap)
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="hi")]},
        config=_config(model, step_cap),
    )
    assert model.calls == step_cap
    assert result["messages"][-1].content == "final answer"


class _RecordingTool:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def ainvoke(self, args: dict[str, Any]) -> str:
        self.calls.append(args)
        return "document text"


class _ToolRouteModel:
    def __init__(self) -> None:
        self.calls = 0
        self.seen: list[list[Any]] = []

    async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
        self.calls += 1
        self.seen.append(list(messages))
        if self.calls == 1:
            return AIMessage(
                content="",
                tool_calls=[
                    {"name": "search", "args": {"query": "refund"}, "id": "c1"},
                    {"name": "missing", "args": {}, "id": "c2"},
                ],
            )
        return AIMessage(content="final answer")


async def test_tool_calls_route_to_tools_then_back_to_the_model() -> None:
    graph = build_graph()
    model = _ToolRouteModel()
    tool = _RecordingTool()
    config = {
        "configurable": {
            "model": model,
            "system_prompt": "Test prompt",
            "tool_map": {"search": tool},
        }
    }

    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="Find the refund policy")]},
        config=config,
    )

    assert model.calls == 2
    assert tool.calls == [{"query": "refund"}]
    types = [message.type for message in result["messages"]]
    assert types == ["human", "ai", "tool", "tool", "ai"]
    assert result["messages"][-1].content == "final answer"

    tool_messages = [
        message for message in model.seen[1] if isinstance(message, ToolMessage)
    ]
    assert [message.tool_call_id for message in tool_messages] == ["c1", "c2"]
    assert tool_messages[0].content == "document text"
    assert "not available for this user" in tool_messages[1].content


async def test_a_plain_answer_ends_the_loop_without_a_tool_step() -> None:
    class _AnswerModel:
        def __init__(self) -> None:
            self.calls = 0

        async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
            self.calls += 1
            return AIMessage(content="direct answer")

    graph = build_graph()
    model = _AnswerModel()
    tool = _RecordingTool()
    config = {
        "configurable": {
            "model": model,
            "system_prompt": "Test prompt",
            "tool_map": {"search": tool},
        }
    }

    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="Hi")]},
        config=config,
    )

    assert model.calls == 1
    assert tool.calls == []
    assert [message.type for message in result["messages"]] == ["human", "ai"]


class _BoundLoopModel(_LoopModel):
    def bind_tools(self, tools: Any) -> _BoundLoopModel:
        return self


class _FakeGateway:
    def __init__(self, model: Any) -> None:
        self.model = model

    async def chat_model(self, model: str, temperature: float, max_tokens: int) -> Any:
        return self.model


@asynccontextmanager
async def _fake_session_factory():
    yield None


async def test_runner_reports_the_step_limit_error(monkeypatch: Any) -> None:
    saver = InMemorySaver()
    monkeypatch.setattr(graph_module, "_checkpointer", saver)
    model = _BoundLoopModel()

    async def fake_build_tools(**kwargs: Any) -> dict[str, Any]:
        return {"search": _Tool()}

    async def fake_get_graph(*args: Any) -> Any:
        return build_graph()

    async def fake_save_step(self: Any, *args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(runner_module, "build_tools", fake_build_tools)
    monkeypatch.setattr(runner_module, "get_graph", fake_get_graph)
    monkeypatch.setattr(AgentRunner, "_save_step", fake_save_step)

    runner = AgentRunner(
        gateway=_FakeGateway(model),  # type: ignore[arg-type]
        session_factory=_fake_session_factory,  # type: ignore[arg-type]
        organization="",
    )
    version = SimpleNamespace(
        id=uuid.uuid4(),
        version=1,
        prompt="Test prompt",
        model="stub",
        temperature=0.0,
        max_tokens=100,
        step_cap=2,
    )
    outcome = RunOutcome()
    events = [
        event
        async for event in runner.stream(
            run_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            version=version,  # type: ignore[arg-type]
            user_id=uuid.uuid4(),
            scopes=[],
            thread_id=uuid.uuid4(),
            text="Hi",
            history=[],
            outcome=outcome,
        )
    ]

    errors = [event for event in events if event["event"] == "error"]
    assert errors == [
        {
            "event": "error",
            "data": {
                "code": "step_limit",
                "message": "The agent reached its step limit before it finished.",
            },
        }
    ]
    assert model.calls == 2
    assert outcome.error_code == "step_limit"


class _ResumeModel:
    def __init__(self) -> None:
        self.calls = 0
        self.seen: list[list[Any]] = []

    async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
        self.calls += 1
        self.seen.append(list(messages))
        if self.calls == 1:
            return AIMessage(
                content="",
                tool_calls=[{"name": "search", "args": {}, "id": "c1"}],
            )
        if self.calls == 2:
            return AIMessage(content="first answer")
        return AIMessage(content="second answer")


async def test_checkpoint_resume_continues_the_same_thread_across_turns(
    monkeypatch: Any,
) -> None:
    monkeypatch.setattr(graph_module, "_checkpointer", InMemorySaver())
    graph = build_graph()
    model = _ResumeModel()
    tool = _RecordingTool()

    def config(thread_id: str, prompt: str) -> dict[str, Any]:
        return {
            "configurable": {
                "thread_id": thread_id,
                "model": model,
                "system_prompt": prompt,
                "tool_map": {"search": tool},
            }
        }

    first = config("resume-thread", "Prompt one")
    await graph.ainvoke({"messages": [HumanMessage(content="q1")]}, config=first)
    saved = await graph.aget_state(first)
    assert saved.values["messages"]
    assert [message.type for message in saved.values["messages"]] == [
        "human",
        "ai",
        "tool",
        "ai",
    ]

    # A resumed turn sends only the new user message and uses the current prompt.
    second = config("resume-thread", "Prompt two")
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="q2")]}, config=second
    )

    assert model.calls == 3
    assert tool.calls == [{}]
    resumed_prompt = model.seen[-1]
    assert resumed_prompt[0].content == "Prompt two"
    assert [message.content for message in resumed_prompt[1:]] == [
        "q1",
        "first answer",
        "q2",
    ]
    assert result["messages"][-1].content == "second answer"
    assert [message.content for message in result["messages"]] == [
        "q1",
        "first answer",
        "q2",
        "second answer",
    ]

    other = config("other-thread", "Prompt two")
    fresh = await graph.aget_state(other)
    assert fresh.values == {}
