"""Answer scoring and citation checks for agent evaluations."""

from __future__ import annotations

import logging
import math
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.db.models import EvalQuestion
from app.llm.gateway import LLMGateway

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


__all__ = [
    "JUDGE_PROMPT",
    "CorrectnessResult",
    "agent_question_text",
    "answer_error",
    "check_correctness",
    "check_numeric",
    "check_with_model",
    "is_numeric_reference",
    "normalize_answer",
    "numbers_in",
    "parse_verdict",
    "retrieval_hit",
    "truncation_error",
]
