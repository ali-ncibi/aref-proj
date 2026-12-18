"""Admin use cases for evaluation questions, runs and results."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import DomainError
from app.core.queue import enqueue_evaluation, get_pool
from app.db.models import Agent, Document, EvalQuestion, EvalResult, EvalRun
from app.services.evaluations import recover_stale_runs, stop_key


class EvaluationAdminError(DomainError):
    """An evaluation admin use case failed."""


@dataclass
class RunPageData:
    rows: list[EvalRun]
    stats: dict[uuid.UUID, dict[str, int]]
    total: int
    limit: int
    offset: int


@dataclass
class RunWithStats:
    run: EvalRun
    stats: dict[str, int] | None


@dataclass
class ResultPageData:
    rows: list[EvalResult]
    total: int
    limit: int
    offset: int


async def _agent_or_raise(db: AsyncSession, agent_id: uuid.UUID) -> Agent:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise EvaluationAdminError("not_found", "Agent not found.")
    return agent


async def _run_or_raise(db: AsyncSession, run_id: uuid.UUID) -> EvalRun:
    run = await db.get(EvalRun, run_id)
    if run is None:
        raise EvaluationAdminError("not_found", "Evaluation run not found.")
    return run


async def _document_or_raise(
    db: AsyncSession, document_id: uuid.UUID | None
) -> None:
    """A missing document would make recall impossible to score."""
    if document_id is None:
        return
    if await db.get(Document, document_id) is None:
        raise EvaluationAdminError(
            "unknown_document", "This document does not exist."
        )


async def _run_stats(
    db: AsyncSession, run_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, int]]:
    """Answer correctness and retrieval hit counts for a page of runs."""
    if not run_ids:
        return {}
    rows = (
        await db.execute(
            select(
                EvalResult.run_id,
                func.count(EvalResult.id)
                .filter(EvalResult.correct.is_not(None))
                .label("scored"),
                func.count(EvalResult.id)
                .filter(EvalResult.correct.is_(True))
                .label("correct"),
                func.count(EvalResult.id)
                .filter(EvalResult.retrieval_hit.is_not(None))
                .label("retrieval_total"),
                func.count(EvalResult.id)
                .filter(EvalResult.retrieval_hit.is_(True))
                .label("retrieval_hits"),
            )
            .where(EvalResult.run_id.in_(run_ids))
            .group_by(EvalResult.run_id)
        )
    ).all()
    return {
        row.run_id: {
            "scored": int(row.scored),
            "correct": int(row.correct),
            "retrieval_total": int(row.retrieval_total),
            "retrieval_hits": int(row.retrieval_hits),
        }
        for row in rows
    }


async def list_questions(
    db: AsyncSession, agent_id: uuid.UUID, lang: str
) -> list[EvalQuestion]:
    return list(
        (
            await db.scalars(
                select(EvalQuestion)
                .where(EvalQuestion.agent_id == agent_id, EvalQuestion.lang == lang)
                .order_by(EvalQuestion.created_at, EvalQuestion.id)
            )
        ).all()
    )


async def create_question(
    db: AsyncSession,
    *,
    agent_id: uuid.UUID,
    lang: str,
    text: str,
    company: str,
    reference_answer: str,
    expected_document_id: uuid.UUID | None,
    expect_absent: bool,
) -> EvalQuestion:
    await _agent_or_raise(db, agent_id)
    await _document_or_raise(db, expected_document_id)
    question = EvalQuestion(
        agent_id=agent_id,
        lang=lang,
        text=text.strip(),
        company=company.strip(),
        reference_answer=reference_answer.strip(),
        selected=True,
        expected_document_id=expected_document_id,
        expect_absent=expect_absent,
    )
    db.add(question)
    await db.commit()
    await db.refresh(question)
    return question


async def update_question(
    db: AsyncSession, question_id: uuid.UUID, changes: dict[str, Any]
) -> EvalQuestion:
    question = await db.get(EvalQuestion, question_id)
    if question is None:
        raise EvaluationAdminError("not_found", "Question not found.")
    if changes.get("text") is not None:
        question.text = str(changes["text"]).strip()
    if changes.get("company") is not None:
        question.company = str(changes["company"]).strip()
    if changes.get("reference_answer") is not None:
        question.reference_answer = str(changes["reference_answer"]).strip()
    if changes.get("selected") is not None:
        question.selected = bool(changes["selected"])
    # An explicit null clears the document, so check which fields were sent.
    if "expected_document_id" in changes:
        expected_document_id = changes["expected_document_id"]
        await _document_or_raise(db, expected_document_id)
        question.expected_document_id = expected_document_id
    if changes.get("expect_absent") is not None:
        question.expect_absent = bool(changes["expect_absent"])
    await db.commit()
    await db.refresh(question)
    return question


async def delete_question(db: AsyncSession, question_id: uuid.UUID) -> None:
    question = await db.get(EvalQuestion, question_id)
    if question is not None:
        await db.delete(question)
        await db.commit()


async def set_selection(
    db: AsyncSession, agent_id: uuid.UUID, lang: str, selected: bool
) -> list[EvalQuestion]:
    """Select or clear every question of one agent and language."""
    rows = (
        await db.scalars(
            select(EvalQuestion).where(
                EvalQuestion.agent_id == agent_id,
                EvalQuestion.lang == lang,
            )
        )
    ).all()
    for row in rows:
        row.selected = selected
    await db.commit()
    return list(rows)


async def list_runs(
    db: AsyncSession,
    agent_id: uuid.UUID,
    *,
    limit: int = settings.page_size,
    offset: int = 0,
) -> RunPageData:
    limit = min(max(limit, 1), settings.page_size)
    offset = max(0, offset)
    await recover_stale_runs(await get_pool(), agent_id)
    total = (
        await db.scalar(
            select(func.count()).select_from(EvalRun).where(EvalRun.agent_id == agent_id)
        )
    ) or 0
    rows = list(
        (
            await db.scalars(
                select(EvalRun)
                .where(EvalRun.agent_id == agent_id)
                .order_by(EvalRun.started_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    stats = await _run_stats(db, [row.id for row in rows])
    return RunPageData(rows=rows, stats=stats, total=total, limit=limit, offset=offset)


async def start_run(
    db: AsyncSession, *, agent_id: uuid.UUID, admin_id: uuid.UUID, lang: str
) -> EvalRun:
    await _agent_or_raise(db, agent_id)
    # A dead worker must not block this agent forever.
    await recover_stale_runs(await get_pool(), agent_id)
    running = await db.scalar(
        select(EvalRun.id).where(
            EvalRun.agent_id == agent_id, EvalRun.status == "running"
        )
    )
    if running is not None:
        raise EvaluationAdminError(
            "already_running",
            "This agent already has a running evaluation. Stop it first.",
        )
    selected = (
        await db.scalar(
            select(func.count())
            .select_from(EvalQuestion)
            .where(
                EvalQuestion.agent_id == agent_id,
                EvalQuestion.lang == lang,
                EvalQuestion.selected.is_(True),
            )
        )
    ) or 0
    if selected == 0:
        raise EvaluationAdminError("no_questions", "Select at least one question.")

    run = EvalRun(
        agent_id=agent_id,
        created_by=admin_id,
        lang=lang,
        status="running",
        total=min(selected, settings.eval_max_questions),
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    await enqueue_evaluation(run.id)
    return run


async def get_run(db: AsyncSession, run_id: uuid.UUID) -> RunWithStats:
    run = await _run_or_raise(db, run_id)
    if run.status == "running":
        await recover_stale_runs(await get_pool(), run.agent_id)
        await db.refresh(run)
    stats = await _run_stats(db, [run.id])
    return RunWithStats(run=run, stats=stats.get(run.id))


async def stop_run(db: AsyncSession, run_id: uuid.UUID) -> RunWithStats:
    run = await _run_or_raise(db, run_id)
    if run.status == "running":
        pool = await get_pool()
        await recover_stale_runs(pool, run.agent_id)
        await db.refresh(run)
        if run.status == "running":
            await pool.set(stop_key(run_id), "1", ex=60 * 60 * 24)
    stats = await _run_stats(db, [run.id])
    return RunWithStats(run=run, stats=stats.get(run.id))


async def list_results(
    db: AsyncSession,
    run_id: uuid.UUID,
    *,
    limit: int = settings.page_size,
    offset: int = 0,
) -> ResultPageData:
    await _run_or_raise(db, run_id)
    limit = min(max(limit, 1), settings.page_size)
    offset = max(0, offset)
    total = (
        await db.scalar(
            select(func.count())
            .select_from(EvalResult)
            .where(EvalResult.run_id == run_id)
        )
    ) or 0
    rows = list(
        (
            await db.scalars(
                select(EvalResult)
                .where(EvalResult.run_id == run_id)
                .order_by(EvalResult.created_at, EvalResult.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return ResultPageData(rows=rows, total=total, limit=limit, offset=offset)


async def set_feedback(
    db: AsyncSession, result_id: uuid.UUID, feedback: str, notes: str
) -> EvalResult:
    result = await db.get(EvalResult, result_id)
    if result is None:
        raise EvaluationAdminError("not_found", "Result not found.")
    result.feedback = "" if feedback == "none" else feedback
    result.notes = notes
    await db.commit()
    await db.refresh(result)
    return result
