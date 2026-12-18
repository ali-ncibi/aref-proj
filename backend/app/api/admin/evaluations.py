from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.errors import to_http
from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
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
from app.services import evaluation_admin as service

router = APIRouter(prefix="/evaluations")


def _http_error(exc: service.EvaluationAdminError) -> HTTPException:
    return to_http(
        exc,
        {
            "not_found": status.HTTP_404_NOT_FOUND,
            "already_running": status.HTTP_409_CONFLICT,
        },
    )


def _run_out(run, stats: dict[str, int] | None = None) -> EvalRunOut:
    out = EvalRunOut.model_validate(run)
    if stats:
        out = out.model_copy(update=stats)
    return out


@router.get("/questions", response_model=list[EvalQuestionOut])
async def list_questions(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession, lang: str = "en"
) -> list[EvalQuestionOut]:
    rows = await service.list_questions(db, agent_id, lang)
    return [EvalQuestionOut.model_validate(row) for row in rows]


@router.post("/questions", response_model=EvalQuestionOut, status_code=201)
async def create_question(
    body: EvalQuestionCreate, admin: AdminUser, db: DbSession
) -> EvalQuestionOut:
    try:
        question = await service.create_question(
            db,
            agent_id=body.agent_id,
            lang=body.lang,
            text=body.text,
            company=body.company,
            reference_answer=body.reference_answer,
            expected_document_id=body.expected_document_id,
            expect_absent=body.expect_absent,
        )
    except service.EvaluationAdminError as exc:
        raise _http_error(exc) from exc
    return EvalQuestionOut.model_validate(question)


@router.patch("/questions/{question_id}", response_model=EvalQuestionOut)
async def update_question(
    question_id: uuid.UUID, body: EvalQuestionUpdate, admin: AdminUser, db: DbSession
) -> EvalQuestionOut:
    try:
        question = await service.update_question(
            db, question_id, body.model_dump(exclude_unset=True)
        )
    except service.EvaluationAdminError as exc:
        raise _http_error(exc) from exc
    return EvalQuestionOut.model_validate(question)


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(
    question_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> None:
    await service.delete_question(db, question_id)


@router.put("/questions/selection", response_model=list[EvalQuestionOut])
async def set_selection(
    body: EvalSelectionUpdate, admin: AdminUser, db: DbSession
) -> list[EvalQuestionOut]:
    rows = await service.set_selection(db, body.agent_id, body.lang, body.selected)
    return [EvalQuestionOut.model_validate(row) for row in rows]


@router.get("/runs", response_model=EvalRunPage)
async def list_runs(
    agent_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    limit: int = settings.page_size,
    offset: int = 0,
) -> EvalRunPage:
    page = await service.list_runs(db, agent_id, limit=limit, offset=offset)
    return EvalRunPage(
        items=[_run_out(row, page.stats.get(row.id)) for row in page.rows],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post("/runs", response_model=EvalRunOut, status_code=201)
async def start_run(
    body: EvalRunCreate, admin: AdminUser, db: DbSession
) -> EvalRunOut:
    try:
        run = await service.start_run(
            db, agent_id=body.agent_id, admin_id=admin.id, lang=body.lang
        )
    except service.EvaluationAdminError as exc:
        raise _http_error(exc) from exc
    return _run_out(run)


@router.get("/runs/{run_id}", response_model=EvalRunOut)
async def get_run(
    run_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> EvalRunOut:
    try:
        found = await service.get_run(db, run_id)
    except service.EvaluationAdminError as exc:
        raise _http_error(exc) from exc
    return _run_out(found.run, found.stats)


@router.post("/runs/{run_id}/stop", response_model=EvalRunOut)
async def stop_run(
    run_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> EvalRunOut:
    try:
        found = await service.stop_run(db, run_id)
    except service.EvaluationAdminError as exc:
        raise _http_error(exc) from exc
    return _run_out(found.run, found.stats)


@router.get("/runs/{run_id}/results", response_model=EvalResultPage)
async def list_results(
    run_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    limit: int = settings.page_size,
    offset: int = 0,
) -> EvalResultPage:
    try:
        page = await service.list_results(db, run_id, limit=limit, offset=offset)
    except service.EvaluationAdminError as exc:
        raise _http_error(exc) from exc
    return EvalResultPage(
        items=[EvalResultOut.model_validate(row) for row in page.rows],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.patch("/results/{result_id}", response_model=EvalResultOut)
async def set_feedback(
    result_id: uuid.UUID, body: EvalFeedbackUpdate, admin: AdminUser, db: DbSession
) -> EvalResultOut:
    try:
        result = await service.set_feedback(
            db, result_id, body.feedback, body.notes
        )
    except service.EvaluationAdminError as exc:
        raise _http_error(exc) from exc
    return EvalResultOut.model_validate(result)
