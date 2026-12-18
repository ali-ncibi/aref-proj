from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.db.models import Agent, Document, EvalQuestion, EvalResult, EvalRun
from app.schemas import (
    EvalFeedbackUpdate,
    EvalQuestionCreate,
    EvalQuestionOut,
    EvalQuestionUpdate,
    EvalResultOut,
    EvalResultPage,
    EvalRunCreate,
    EvalRunOut,
    EvalRunPage,
    EvalSelectionUpdate,
)
from app.services.evaluations import recover_stale_runs, stop_key
from app.workers.queue import enqueue_evaluation, get_pool

router = APIRouter(prefix="/evaluations")


async def _agent_or_404(db, agent_id: uuid.UUID) -> Agent:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Agent not found."},
        )
    return agent


async def _run_or_404(db, run_id: uuid.UUID) -> EvalRun:
    run = await db.get(EvalRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Evaluation run not found."},
        )
    return run


def _run_out(run: EvalRun, stats: dict[str, int] | None = None) -> EvalRunOut:
    out = EvalRunOut.model_validate(run)
    if stats:
        out = out.model_copy(update=stats)
    return out


async def _run_stats(db, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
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


@router.get("/questions", response_model=list[EvalQuestionOut])
async def list_questions(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession, lang: str = "en"
) -> list[EvalQuestionOut]:
    rows = (
        await db.scalars(
            select(EvalQuestion)
            .where(EvalQuestion.agent_id == agent_id, EvalQuestion.lang == lang)
            .order_by(EvalQuestion.created_at, EvalQuestion.id)
        )
    ).all()
    return [EvalQuestionOut.model_validate(row) for row in rows]


async def _document_or_400(db, document_id: uuid.UUID | None) -> None:
    """A missing document would make recall impossible to score."""
    if document_id is None:
        return
    if await db.get(Document, document_id) is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "unknown_document", "message": "This document does not exist."},
        )


@router.post("/questions", response_model=EvalQuestionOut, status_code=201)
async def create_question(
    body: EvalQuestionCreate, admin: AdminUser, db: DbSession
) -> EvalQuestionOut:
    await _agent_or_404(db, body.agent_id)
    await _document_or_400(db, body.expected_document_id)
    question = EvalQuestion(
        agent_id=body.agent_id,
        lang=body.lang,
        text=body.text.strip(),
        company=body.company.strip(),
        reference_answer=body.reference_answer.strip(),
        selected=True,
        expected_document_id=body.expected_document_id,
        expect_absent=body.expect_absent,
    )
    db.add(question)
    await db.commit()
    await db.refresh(question)
    return EvalQuestionOut.model_validate(question)


@router.patch("/questions/{question_id}", response_model=EvalQuestionOut)
async def update_question(
    question_id: uuid.UUID, body: EvalQuestionUpdate, admin: AdminUser, db: DbSession
) -> EvalQuestionOut:
    question = await db.get(EvalQuestion, question_id)
    if question is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Question not found."},
        )
    if body.text is not None:
        question.text = body.text.strip()
    if body.company is not None:
        question.company = body.company.strip()
    if body.reference_answer is not None:
        question.reference_answer = body.reference_answer.strip()
    if body.selected is not None:
        question.selected = body.selected
    # An explicit null clears the document, so check which fields were sent.
    if "expected_document_id" in body.model_fields_set:
        await _document_or_400(db, body.expected_document_id)
        question.expected_document_id = body.expected_document_id
    if body.expect_absent is not None:
        question.expect_absent = body.expect_absent
    await db.commit()
    await db.refresh(question)
    return EvalQuestionOut.model_validate(question)


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(question_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    question = await db.get(EvalQuestion, question_id)
    if question is not None:
        await db.delete(question)
        await db.commit()


@router.put("/questions/selection", response_model=list[EvalQuestionOut])
async def set_selection(
    body: EvalSelectionUpdate, admin: AdminUser, db: DbSession
) -> list[EvalQuestionOut]:
    """Select or clear every question of one agent and language."""
    rows = (
        await db.scalars(
            select(EvalQuestion).where(
                EvalQuestion.agent_id == body.agent_id,
                EvalQuestion.lang == body.lang,
            )
        )
    ).all()
    for row in rows:
        row.selected = body.selected
    await db.commit()
    return [EvalQuestionOut.model_validate(row) for row in rows]


@router.get("/runs", response_model=EvalRunPage)
async def list_runs(
    agent_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    limit: int = settings.page_size,
    offset: int = 0,
) -> EvalRunPage:
    limit = min(max(limit, 1), settings.page_size)
    offset = max(0, offset)
    await recover_stale_runs(await get_pool(), agent_id)
    total = (
        await db.scalar(
            select(func.count()).select_from(EvalRun).where(EvalRun.agent_id == agent_id)
        )
    ) or 0
    rows = (
        await db.scalars(
            select(EvalRun)
            .where(EvalRun.agent_id == agent_id)
            .order_by(EvalRun.started_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    stats = await _run_stats(db, [row.id for row in rows])
    return EvalRunPage(
        items=[_run_out(row, stats.get(row.id)) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/runs", response_model=EvalRunOut, status_code=201)
async def start_run(body: EvalRunCreate, admin: AdminUser, db: DbSession) -> EvalRunOut:
    await _agent_or_404(db, body.agent_id)
    # A dead worker must not block this agent forever.
    await recover_stale_runs(await get_pool(), body.agent_id)
    running = await db.scalar(
        select(EvalRun.id).where(
            EvalRun.agent_id == body.agent_id, EvalRun.status == "running"
        )
    )
    if running is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "already_running",
                "message": "This agent already has a running evaluation. Stop it first.",
            },
        )
    selected = (
        await db.scalar(
            select(func.count())
            .select_from(EvalQuestion)
            .where(
                EvalQuestion.agent_id == body.agent_id,
                EvalQuestion.lang == body.lang,
                EvalQuestion.selected.is_(True),
            )
        )
    ) or 0
    if selected == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "no_questions", "message": "Select at least one question."},
        )

    run = EvalRun(
        agent_id=body.agent_id,
        created_by=admin.id,
        lang=body.lang,
        status="running",
        total=min(selected, settings.eval_max_questions),
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    await enqueue_evaluation(run.id)
    return _run_out(run)


@router.get("/runs/{run_id}", response_model=EvalRunOut)
async def get_run(run_id: uuid.UUID, admin: AdminUser, db: DbSession) -> EvalRunOut:
    run = await _run_or_404(db, run_id)
    if run.status == "running":
        await recover_stale_runs(await get_pool(), run.agent_id)
        await db.refresh(run)
    stats = await _run_stats(db, [run.id])
    return _run_out(run, stats.get(run.id))


@router.post("/runs/{run_id}/stop", response_model=EvalRunOut)
async def stop_run(run_id: uuid.UUID, admin: AdminUser, db: DbSession) -> EvalRunOut:
    run = await _run_or_404(db, run_id)
    if run.status == "running":
        pool = await get_pool()
        await recover_stale_runs(pool, run.agent_id)
        await db.refresh(run)
        if run.status == "running":
            await pool.set(stop_key(run_id), "1", ex=60 * 60 * 24)
    stats = await _run_stats(db, [run.id])
    return _run_out(run, stats.get(run.id))


@router.get("/runs/{run_id}/results", response_model=EvalResultPage)
async def list_results(
    run_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    limit: int = settings.page_size,
    offset: int = 0,
) -> EvalResultPage:
    await _run_or_404(db, run_id)
    limit = min(max(limit, 1), settings.page_size)
    offset = max(0, offset)
    total = (
        await db.scalar(
            select(func.count()).select_from(EvalResult).where(EvalResult.run_id == run_id)
        )
    ) or 0
    rows = (
        await db.scalars(
            select(EvalResult)
            .where(EvalResult.run_id == run_id)
            .order_by(EvalResult.created_at, EvalResult.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return EvalResultPage(
        items=[EvalResultOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.patch("/results/{result_id}", response_model=EvalResultOut)
async def set_feedback(
    result_id: uuid.UUID, body: EvalFeedbackUpdate, admin: AdminUser, db: DbSession
) -> EvalResultOut:
    result = await db.get(EvalResult, result_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Result not found."},
        )
    result.feedback = "" if body.feedback == "none" else body.feedback
    result.notes = body.notes
    await db.commit()
    await db.refresh(result)
    return EvalResultOut.model_validate(result)
