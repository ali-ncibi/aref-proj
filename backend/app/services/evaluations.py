"""Run an agent against its golden questions and store every answer."""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from arq.connections import ArqRedis
from sqlalchemy import select

from app.core.config import settings
from app.core.run_config import evaluation_config
from app.core.tenant import open_row_scope, scoped_session
from app.db.models import (
    Agent,
    AgentVersion,
    EvalQuestion,
    EvalResult,
    EvalRun,
    User,
)
from app.llm.gateway import LLMGateway
from app.services.agent_config import scopes_for
from app.services.agent_run import (
    RunOutcome,
    collect_run,
    finish_run,
    prepare_run,
    start_run,
)
from app.services.eval_scoring import (
    JUDGE_PROMPT,
    CorrectnessResult,
    agent_question_text,
    answer_error,
    check_correctness,
    check_numeric,
    check_with_model,
    is_numeric_reference,
    normalize_answer,
    numbers_in,
    parse_verdict,
    retrieval_hit,
    truncation_error,
)

log = logging.getLogger(__name__)

__all__ = [
    "JUDGE_PROMPT",
    "CorrectnessResult",
    "agent_question_text",
    "alive_key",
    "answer_error",
    "check_correctness",
    "check_numeric",
    "check_with_model",
    "is_numeric_reference",
    "normalize_answer",
    "numbers_in",
    "parse_verdict",
    "recover_stale_runs",
    "retrieval_hit",
    "run_evaluation",
    "stop_key",
    "touch",
    "truncation_error",
]


def stop_key(run_id: uuid.UUID) -> str:
    return f"eval:stop:{run_id}"


def alive_key(run_id: uuid.UUID) -> str:
    return f"eval:alive:{run_id}"


async def touch(run_id: uuid.UUID, redis: ArqRedis | None) -> None:
    """Refresh the heartbeat of a running evaluation."""
    if redis is not None:
        await redis.set(alive_key(run_id), "1", ex=settings.eval_stale_seconds)


async def recover_stale_runs(
    redis: ArqRedis | None,
    agent_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
) -> int:
    """Close evaluations whose worker died. Their saved results stay.

    A run is stale when it says 'running', has no heartbeat in Redis, and its
    updated_at is older than the stale limit. A live worker refreshes the
    heartbeat after every question, so a slow question is not cut short.

    A cron passes the tenant. A request keeps the scope it already has.
    """
    closed = 0
    async with scoped_session(tenant_id) as db:
        stmt = select(EvalRun).where(EvalRun.status == "running")
        if agent_id is not None:
            stmt = stmt.where(EvalRun.agent_id == agent_id)
        rows = (await db.scalars(stmt)).all()
        now = datetime.now(UTC)
        for run in rows:
            if redis is not None and await redis.exists(alive_key(run.id)):
                continue
            if (now - run.updated_at).total_seconds() < settings.eval_stale_seconds:
                continue
            run.status = "error"
            run.error = (
                "The worker stopped before this run finished. "
                "The answers saved before the stop are kept."
            )
            run.finished_at = now
            closed += 1
        if closed:
            await db.commit()
    return closed


def _rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Make JSONB-safe copies: a citation may hold a UUID."""
    out: list[dict[str, Any]] = []
    for item in items:
        row = dict(item)
        if row.get("document_id") is not None:
            row["document_id"] = str(row["document_id"])
        out.append(row)
    return out


async def run_evaluation(run_id: uuid.UUID, redis: ArqRedis | None) -> None:
    """Run the selected questions one by one. Safe to call once per run."""
    async with scoped_session() as db:
        run = await open_row_scope(db, EvalRun, run_id)
        if run is None or run.status != "running":
            return
        # Every later session names this tenant, because the job has no request.
        tenant_id = run.tenant_id
        setup = await prepare_run(db, tenant_id)
        agent = await db.get(Agent, run.agent_id)
        version = await db.scalar(
            select(AgentVersion)
            .where(AgentVersion.agent_id == run.agent_id)
            .order_by(AgentVersion.version.desc())
        )
        if agent is None or version is None:
            run.status = "error"
            run.error = "This agent has no version to test."
            run.finished_at = datetime.now(UTC)
            await db.commit()
            return

        # A retried job must not answer the same question twice.
        answered = set(
            (
                await db.scalars(
                    select(EvalResult.question_id).where(EvalResult.run_id == run_id)
                )
            ).all()
        )
        stmt = select(EvalQuestion).where(
            EvalQuestion.agent_id == run.agent_id,
            EvalQuestion.lang == run.lang,
            EvalQuestion.selected.is_(True),
        )
        if answered:
            stmt = stmt.where(EvalQuestion.id.notin_(answered))
        questions = (
            await db.scalars(
                stmt.order_by(EvalQuestion.created_at, EvalQuestion.id).limit(
                    settings.eval_max_questions
                )
            )
        ).all()
        if not questions and answered:
            # The whole run was answered before the worker restarted.
            run.status = "completed"
            run.finished_at = datetime.now(UTC)
            await db.commit()
            return
        if not questions:
            run.status = "error"
            run.error = "No questions are selected for this language."
            run.finished_at = datetime.now(UTC)
            await db.commit()
            return

        user_id = run.created_by or await db.scalar(
            select(User.id).where(User.role == "admin").limit(1)
        )
        if user_id is None:
            run.status = "error"
            run.error = "No admin account is available to run the agent."
            run.finished_at = datetime.now(UTC)
            await db.commit()
            return

        scopes = await scopes_for(db, version.id)
        run.agent_version_id = version.id
        # Keep the original size when a retried job answers the rest.
        run.total = max(run.total, len(questions) + len(answered))
        await db.commit()
        await touch(run_id, redis)

    agent_id = run.agent_id
    stopped = False

    for question in questions:
        if redis is not None and await redis.exists(stop_key(run_id)):
            stopped = True
            break

        started = time.monotonic()
        outcome = RunOutcome()
        correct: bool | None = None
        score_method = ""
        score_reason = ""
        try:
            async with scoped_session(tenant_id) as db:
                history_run_id = await start_run(
                    db,
                    agent_id=agent_id,
                    version=version,
                    user_id=user_id,
                    snapshot=evaluation_config(version),
                )
                await collect_run(
                    db=db,
                    setup=setup,
                    run_id=history_run_id,
                    agent_id=agent_id,
                    version=version,
                    user_id=user_id,
                    scopes=scopes,
                    thread_id=uuid.uuid4(),
                    text=agent_question_text(question),
                    history=[],
                    outcome=outcome,
                )

                runner_error = outcome.error
                # An agent with documents must cite them, or the answer is not
                # useful. An absent-fact question is the other way round.
                citation_error = answer_error(
                    expect_absent=question.expect_absent,
                    text=outcome.text,
                    citations=outcome.citations,
                    has_scopes=bool(scopes),
                    error=runner_error,
                )
                correctness = CorrectnessResult()
                if not runner_error:
                    correctness = await check_correctness(
                        LLMGateway(db),
                        version.model or None,
                        question=question.text,
                        reference=question.reference_answer,
                        answer=outcome.text,
                    )
                outcome.prompt_tokens += correctness.prompt_tokens
                outcome.completion_tokens += correctness.completion_tokens
                outcome.error = (
                    truncation_error(outcome.truncated)
                    or citation_error
                    or correctness.error
                )
                correct = correctness.correct
                score_method = correctness.method
                score_reason = correctness.reason
                passed = (
                    bool(outcome.text.strip())
                    and not outcome.error
                    and correct is not False
                )

                # The token report counts every run, evaluations included.
                await finish_run(
                    db,
                    history_run_id,
                    outcome,
                    agent_id=agent_id,
                    user_id=user_id,
                    passed=passed,
                    error_override=(
                        outcome.error or (score_reason if correct is False else None)
                    ),
                )
                await db.commit()
        except Exception as exc:  # one bad question must not stop the run
            log.exception("evaluation %s question %s failed", run_id, question.id)
            outcome.error = str(exc)[:1000]

        retrieval = retrieval_hit(
            question.expected_document_id, outcome.retrieved_documents, outcome.citations
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        tools = [{"name": name} for name in _tool_names(outcome.tool_calls)]
        answer = outcome.text.strip()
        ok = bool(answer) and not outcome.error and correct is not False

        async with scoped_session(tenant_id) as db:
            stored_run = await db.get(EvalRun, run_id)
            if stored_run is None or stored_run.status != "running":
                # The run was closed while this question was running: keep the
                # old answer out, and stop here.
                log.warning("evaluation %s is no longer running, stopping", run_id)
                return
            db.add(
                EvalResult(
                    run_id=run_id,
                    question_id=question.id,
                    question=question.text,
                    reference_answer=question.reference_answer,
                    answer=outcome.text,
                    ok=ok,
                    correct=correct,
                    score_method=score_method,
                    score_reason=score_reason,
                    retrieval_hit=retrieval,
                    duration_ms=duration_ms,
                    tools=tools,
                    citations=_rows(outcome.citations),
                    error=outcome.error,
                )
            )
            if ok:
                stored_run.succeeded += 1
            else:
                stored_run.failed += 1
            await db.commit()

        await touch(run_id, redis)
        stopped = bool(redis is not None and await redis.exists(stop_key(run_id)))

    async with scoped_session(tenant_id) as db:
        stored_run = await db.get(EvalRun, run_id)
        # Do not reopen a run that the recovery step already closed.
        if stored_run is not None and stored_run.status == "running":
            stored_run.status = "stopped" if stopped else "completed"
            stored_run.finished_at = datetime.now(UTC)
            await db.commit()
    if redis is not None:
        await redis.delete(stop_key(run_id))
        await redis.delete(alive_key(run_id))
    log.info("evaluation %s finished (%s)", run_id, "stopped" if stopped else "completed")


def _tool_names(calls: list[dict[str, Any]]) -> list[str]:
    seen: dict[str, None] = {}
    for call in calls:
        name = str(call.get("name") or "").strip()
        if name:
            seen.setdefault(name, None)
    return list(seen)
