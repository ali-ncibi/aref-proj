"""Run an agent against its golden questions and store every answer."""

from __future__ import annotations

import logging
import math
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from arq.connections import ArqRedis
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import select

from app.agents.runner import AgentRunner, RunOutcome
from app.core.config import settings
from app.core.run_config import evaluation_config
from app.core.tenant import open_row_scope, scoped_session, scoped_session_factory
from app.db.models import (
    Agent,
    AgentVersion,
    EvalQuestion,
    EvalResult,
    EvalRun,
    Run,
    User,
)
from app.llm.gateway import LLMGateway
from app.services import usage
from app.services.agent_config import scopes_for
from app.services.organization import organization_for
from app.services.runs import step_recorder

log = logging.getLogger(__name__)

_CITATION_MARK = re.compile(r"\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\]")
_NUMBER = re.compile(r"[-+]?\(?[$€£]?\d[\d,]*(?:\.\d+)?\)?")
# Reference answers are often rounded, for example $8.70B for 8,738 million.
_NUMERIC_REL_TOL = 0.01
JUDGE_PROMPT = (
    "You grade answers for a document question-answering test. Compare the candidate answer "
    "with the reference answer. Ignore citation markers like [1], formatting, and extra "
    "explanation. The candidate is correct when it gives the same main conclusion, the same "
    "requested number(s) or entity, and the reference's main reasons. Treat equivalent "
    "wording and units as the same: for a margin change, 'declined by 1.7 percentage "
    "points' matches 'decreased by 1.7%'. Small rounding differences are fine, such as "
    "36.5% for 36%. Missing minor supporting details does not make the answer wrong when "
    "the main conclusion and numbers match. A missing or wrong main conclusion, requested "
    "number, or entity is wrong. Reply with exactly PASS or FAIL on the first line, "
    "followed by one short sentence that names the matched or missing fact."
)


@dataclass
class CorrectnessResult:
    correct: bool | None = None
    method: str = ""
    reason: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str | None = None


def _strip_citations(text: str) -> str:
    return _CITATION_MARK.sub(" ", text)


def normalize_answer(text: str) -> str:
    """Compare wording without case, citation markers, markdown or extra spaces."""
    text = _strip_citations(text).lower()
    for old, new in (("–", "-"), ("—", "-"), ("’", "'"), ("“", '"'), ("”", '"')):
        text = text.replace(old, new)
    text = re.sub(r"[*_`#]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip(" .,;:")


def numbers_in(text: str) -> list[Decimal]:
    values: list[Decimal] = []
    for match in _NUMBER.finditer(_strip_citations(text)):
        raw = match.group(0)
        negative = raw.startswith("-") or (raw.startswith("(") and raw.endswith(")"))
        token = raw.strip("()+-$€£").replace(",", "")
        try:
            value = Decimal(token)
        except InvalidOperation:
            continue
        values.append(-value if negative else value)
    return values


def is_numeric_reference(reference: str) -> bool:
    """A short answer that is only a number, money or a percent."""
    text = _strip_citations(reference).strip().lower()
    if not text or len(text) > 80:
        return False
    text = text.replace("$", "").replace("€", "").replace("£", "")
    text = re.sub(r"\b(?:usd|million|billion|thousand|percent|mn|bn|m|b|k)\b", "", text)
    text = text.replace("%", "").replace(",", "")
    text = re.sub(r"\s+", "", text)
    return bool(text) and bool(re.fullmatch(r"[+-]?\(?\d+(?:\.\d+)?\)?", text))


def check_numeric(reference: str, answer: str) -> CorrectnessResult:
    expected = numbers_in(reference)
    actual = numbers_in(answer)
    if not expected:
        return CorrectnessResult(None, "", "The reference answer has no number to compare.")
    for value in expected:
        if not any(
            math.isclose(
                float(value), float(candidate), rel_tol=_NUMERIC_REL_TOL, abs_tol=1e-6
            )
            for candidate in actual
        ):
            return CorrectnessResult(
                False,
                "numeric",
                f"The answer does not contain the reference number {format(value, 'f')}.",
            )
    reason = (
        "The answer contains the reference number."
        if len(expected) == 1
        else "The answer contains all reference numbers."
    )
    return CorrectnessResult(True, "numeric", reason)


def parse_verdict(text: str) -> tuple[bool, str]:
    """Read PASS or FAIL from the first line of the answer check."""
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines:
        return False, "The answer check returned no verdict."
    first = lines[0].strip(" \t*#>-")
    match = re.match(r"^\b(PASS|FAIL)\b\s*[:\-–]?\s*(.*)$", first, re.I)
    if match:
        correct = match.group(1).upper() == "PASS"
        reason = match.group(2).strip()
    else:
        correct = first.lower().startswith("pass")
        reason = first
    if not reason and len(lines) > 1:
        reason = lines[1]
    if not reason:
        reason = (
            "The answer matches the reference answer."
            if correct
            else "The answer does not match the reference answer."
        )
    return correct, reason[:500]


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block if isinstance(block, str) else str(block.get("text", ""))
            for block in content
            if isinstance(block, (str, dict))
        )
    return str(content or "")


async def check_with_model(
    gateway: LLMGateway,
    model_name: str | None,
    *,
    question: str,
    reference: str,
    answer: str,
) -> CorrectnessResult:
    try:
        model = await gateway.chat_model(
            model_name=model_name or None, temperature=0, max_tokens=300
        )
        response = await model.ainvoke(
            [
                SystemMessage(content=JUDGE_PROMPT),
                HumanMessage(
                    content=(
                        f"Question: {question}\n\nReference answer: {reference}\n\n"
                        f"Candidate answer: {answer}"
                    )
                ),
            ]
        )
    except Exception as exc:
        log.exception("answer check failed")
        return CorrectnessResult(
            None,
            "model",
            "",
            error=f"Could not check the answer against the reference answer: {exc}"[:1000],
        )
    text = _message_text(response.content).strip()
    if not text:
        return CorrectnessResult(
            None, "model", "", error="The answer check returned no verdict."
        )
    correct, reason = parse_verdict(text)
    meta = getattr(response, "usage_metadata", None) or {}
    return CorrectnessResult(
        correct=correct,
        method="model",
        reason=reason,
        prompt_tokens=int(meta.get("input_tokens") or 0),
        completion_tokens=int(meta.get("output_tokens") or 0),
    )


async def check_correctness(
    gateway: LLMGateway,
    model_name: str | None,
    *,
    question: str,
    reference: str,
    answer: str,
) -> CorrectnessResult:
    """Check an answer against its reference answer, cheapest check first."""
    reference = reference.strip()
    answer = answer.strip()
    if not reference or not answer:
        return CorrectnessResult()
    if normalize_answer(answer) == normalize_answer(reference):
        return CorrectnessResult(
            True, "exact", "The answer matches the reference answer exactly."
        )
    if is_numeric_reference(reference):
        return check_numeric(reference, answer)
    return await check_with_model(
        gateway, model_name, question=question, reference=reference, answer=answer
    )


def agent_question_text(question: EvalQuestion) -> str:
    """Add company context for the agent without changing the exact question text."""
    company = (question.company or "").strip()
    if not company:
        return question.text
    return f"Company: {company}\n\n{question.text}"


def truncation_error(truncated: bool) -> str | None:
    if not truncated:
        return None
    return "The answer reached the token limit and was cut off."


def retrieval_hit(
    expected_document_id: uuid.UUID | None,
    shown_documents: list[str],
    citations: list[dict[str, Any]] | None = None,
) -> bool | None:
    """Check cited passages, or the passages shown when the answer cites none."""
    if expected_document_id is None:
        return None
    expected = str(expected_document_id)
    cited = {
        str(item.get("document_id"))
        for item in (citations or [])
        if item.get("document_id") is not None
    }
    if cited:
        return expected in cited
    return expected in {str(item) for item in shown_documents}


def answer_error(
    *,
    expect_absent: bool,
    text: str,
    citations: list[dict[str, Any]],
    has_scopes: bool,
    error: str | None,
) -> str | None:
    """Judge one answer. Keywords are spelled out so the tests can read them.

    An absent-fact question is correct when the answer cites nothing. When it
    cites a passage, the agent read a fact that is not there, and the run must
    show that. A normal question still needs one citation.
    """
    if error or not text.strip():
        return error
    if expect_absent:
        if citations:
            return "The answer cites a passage for a fact that is not in the documents."
        return None
    if has_scopes and not citations:
        return "The answer has no citation."
    return None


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
        session_factory = scoped_session_factory(tenant_id)
        organization = await organization_for(db)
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
    version_id = version.id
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
                history_run = Run(
                    user_id=user_id,
                    agent_id=agent_id,
                    agent_version_id=version_id,
                    status="running",
                    config_snapshot=evaluation_config(version),
                )
                db.add(history_run)
                await db.commit()
                await db.refresh(history_run)
                history_run_id = history_run.id
                runner = AgentRunner(
                    gateway=LLMGateway(db),
                    session_factory=session_factory,  # type: ignore[arg-type]
                    organization=organization,
                    on_step=step_recorder(session_factory, history_run_id),  # type: ignore[arg-type]
                )

                async for _event in runner.stream(
                    run_id=history_run_id,
                    agent_id=agent_id,
                    version=version,
                    user_id=user_id,
                    scopes=scopes,
                    thread_id=uuid.uuid4(),
                    text=agent_question_text(question),
                    history=[],
                    outcome=outcome,
                ):
                    pass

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

                stored = await db.get(Run, history_run_id)
                if stored is not None:
                    stored.status = "failed" if not passed else "succeeded"
                    stored.error = outcome.error or (
                        score_reason if correct is False else None
                    )
                    stored.prompt_tokens = outcome.prompt_tokens
                    stored.completion_tokens = outcome.completion_tokens
                    stored.embedding_tokens = outcome.embedding_tokens
                    stored.finished_at = datetime.now(UTC)
                    # The token report counts every run, evaluations included.
                    await usage.record(
                        db,
                        user_id=user_id,
                        agent_id=agent_id,
                        run_id=history_run_id,
                        prompt_tokens=outcome.prompt_tokens,
                        completion_tokens=outcome.completion_tokens,
                        embedding_tokens=outcome.embedding_tokens,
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
