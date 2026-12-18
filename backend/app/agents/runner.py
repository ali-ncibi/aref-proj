from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
)
from langgraph.errors import GraphRecursionError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.citations import pick_citations
from app.agents.graph import get_graph, recursion_limit_for
from app.agents.prompt import prompt_for
from app.agents.registry import build_tools
from app.agents.tools.base import ToolContext
from app.db.models import AgentVersion
from app.llm.errors import ProviderNotConfigured, RerankError
from app.llm.gateway import LLMGateway

log = logging.getLogger(__name__)

StepCallback = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass
class RunOutcome:
    text: str = ""
    citations: list[dict[str, Any]] = field(default_factory=list)
    # Every document that the tools returned to the model.
    retrieved_documents: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    embedding_tokens: int = 0
    error: str | None = None
    error_code: str = "run_failed"
    truncated: bool = False


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in {"text", "text_delta"}:
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return ""


def _usage(message: Any) -> tuple[int, int]:
    meta = getattr(message, "usage_metadata", None) or {}
    return int(meta.get("input_tokens") or 0), int(meta.get("output_tokens") or 0)


def was_truncated(message: Any) -> bool:
    """True when the model stopped because it reached its output token limit."""
    meta = getattr(message, "response_metadata", None) or {}
    return str(meta.get("finish_reason") or "").lower() in {"length", "max_tokens"}


def _fail(outcome: RunOutcome, message: str, code: str) -> dict[str, Any]:
    outcome.error = message
    outcome.error_code = code
    return {"event": "error", "data": {"code": code, "message": message}}


class AgentRunner:
    """Compiles and runs one agent version for one user."""

    def __init__(
        self,
        *,
        gateway: LLMGateway,
        session_factory: async_sessionmaker[AsyncSession],
        organization: str,
        on_step: StepCallback | None = None,
    ) -> None:
        self.gateway = gateway
        self.session_factory = session_factory
        self.organization = organization
        self.on_step = on_step

    async def _emit_step(
        self,
        *,
        kind: str,
        name: str,
        payload: dict[str, Any],
        output: str,
        latency_ms: int,
        tokens: int,
    ) -> None:
        if self.on_step is None:
            return
        await self.on_step(
            {
                "kind": kind,
                "name": name,
                "payload": payload,
                "output": output,
                "latency_ms": latency_ms,
                "tokens": tokens,
            }
        )

    async def stream(
        self,
        *,
        run_id: uuid.UUID,
        agent_id: uuid.UUID,
        version: AgentVersion,
        user_id: uuid.UUID,
        scopes: list[tuple[uuid.UUID, uuid.UUID | None]],
        thread_id: uuid.UUID,
        text: str,
        history: list[BaseMessage],
        outcome: RunOutcome,
    ) -> AsyncIterator[dict[str, Any]]:
        started = time.monotonic()
        try:
            model = await self.gateway.chat_model(
                version.model, version.temperature, version.max_tokens
            )
        except ProviderNotConfigured as exc:
            yield _fail(outcome, str(exc), "provider_missing")
            return

        ctx = ToolContext(
            user_id=user_id,
            run_id=run_id,
            agent_id=agent_id,
            scopes=scopes,
            session_factory=self.session_factory,
            embed=self._embedder(outcome),
        )

        async with self.session_factory() as db:
            tools = await build_tools(
                db=db,
                version=version,
                ctx=ctx,
                gateway=self.gateway,
            )
        if tools:
            model = model.bind_tools(list(tools.values()))

        graph = await get_graph(agent_id, version.version)
        config = {
            "configurable": {
                "thread_id": str(thread_id),
                "model": model,
                "system_prompt": prompt_for(version.prompt, text, self.organization),
                "tool_map": tools,
            },
            # The step cap is the maximum number of model calls.
            "recursion_limit": recursion_limit_for(version.step_cap),
        }

        try:
            state = await graph.aget_state(config)
            resumed = bool(state.values.get("messages"))
            payload: dict[str, Any] = {
                "messages": [HumanMessage(content=text)]
                if resumed
                else [*history, HumanMessage(content=text)]
            }

            step_started = time.monotonic()
            async for mode, chunk in graph.astream(
                payload, config=config, stream_mode=["messages", "updates"]
            ):
                if mode == "messages":
                    message, _meta = chunk
                    if isinstance(message, (AIMessageChunk,)) and not isinstance(
                        message, ToolMessage
                    ):
                        piece = _text_of(message.content)
                        if piece:
                            outcome.text += piece
                            yield {"event": "token", "data": {"text": piece}}
                    continue

                updates = chunk or {}
                for node, update in updates.items():
                    messages = (update or {}).get("messages") or []
                    for message in messages:
                        if node == "agent" and isinstance(message, AIMessage):
                            outcome.truncated = outcome.truncated or was_truncated(message)
                            prompt_tokens, completion_tokens = _usage(message)
                            outcome.prompt_tokens += prompt_tokens
                            outcome.completion_tokens += completion_tokens
                            latency = int((time.monotonic() - step_started) * 1000)
                            step_started = time.monotonic()
                            for call in message.tool_calls or []:
                                outcome.tool_calls.append(
                                    {"name": call.get("name"), "args": call.get("args")}
                                )
                                yield {
                                    "event": "tool_start",
                                    "data": {
                                        "name": call.get("name"),
                                        "args": call.get("args") or {},
                                    },
                                }
                            await self._emit_step(
                                kind="llm",
                                name=str(version.model or "llm"),
                                payload={"tool_calls": message.tool_calls or []},
                                output=_text_of(message.content),
                                latency_ms=latency,
                                tokens=prompt_tokens + completion_tokens,
                            )
                        elif node == "tools" and isinstance(message, ToolMessage):
                            latency = int((time.monotonic() - step_started) * 1000)
                            step_started = time.monotonic()
                            failed = message.content.startswith("Tool error:")
                            yield {
                                "event": "tool_end",
                                "data": {
                                    "name": message.name or "",
                                    "ok": not failed,
                                    "preview": str(message.content)[:400],
                                },
                            }
                            await self._emit_step(
                                kind="tool",
                                name=message.name or "tool",
                                payload={},
                                output=str(message.content),
                                latency_ms=latency,
                                tokens=0,
                            )

            # Cite only the passages the answer refers to by number.
            picked = pick_citations(ctx.candidates, outcome.text)
            outcome.citations = picked
            if picked:
                yield {"event": "citations", "data": {"items": picked}}
        except GraphRecursionError:
            yield _fail(
                outcome,
                "The agent reached its step limit before it finished.",
                "step_limit",
            )
        except (ProviderNotConfigured, RerankError) as exc:
            log.warning("Run %s provider failure: %s", run_id, exc)
            code = (
                "provider_missing"
                if isinstance(exc, ProviderNotConfigured)
                else "provider_failure"
            )
            yield _fail(outcome, str(exc), code)
        except Exception as exc:
            log.exception("Run %s failed", run_id)
            yield _fail(
                outcome,
                f"The model provider or agent runtime failed: {exc}",
                "provider_failure",
            )
        finally:
            outcome.retrieved_documents = list(
                dict.fromkeys(str(item["document_id"]) for item in ctx.candidates)
            )
            duration = int((time.monotonic() - started) * 1000)
            log.info(
                "run %s finished in %sms tokens=%s",
                run_id,
                duration,
                outcome.prompt_tokens + outcome.completion_tokens,
            )

    def _embedder(self, outcome: RunOutcome):
        async def embed(text: str) -> list[float]:
            provider = await self.gateway.provider("embedding")
            result = await self.gateway.embed(provider, [text])
            outcome.embedding_tokens += result.tokens
            return result.vectors[0]

        return embed
