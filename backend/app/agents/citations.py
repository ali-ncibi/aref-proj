"""Citation markers: reading [n] numbers and mapping them to passages."""

from __future__ import annotations

import re
from typing import Any

from app.core.config import settings

# A source number has at most the digits of CITATION_MAX_NUMBER (999 by default).
CITATION_DIGITS = rf"\d{{1,{len(str(settings.citation_max_number))}}}"
CITATION_GROUP = re.compile(
    rf"\[\s*({CITATION_DIGITS}(?:\s*[,;]\s*{CITATION_DIGITS})*)\s*\]"
)


def cited_numbers(text: str) -> set[int]:
    """Read [1], [1, 2] and [1;2] the same way."""
    numbers: set[int] = set()
    for group in CITATION_GROUP.findall(text):
        numbers.update(int(number) for number in re.findall(CITATION_DIGITS, group))
    return numbers


def pick_citations(candidates: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Keep only the passages the answer refers to by number, one per page."""
    used = cited_numbers(text)
    picked: list[dict[str, Any]] = []
    seen: set[tuple[str, Any]] = set()
    for item in candidates:
        if item["index"] not in used:
            continue
        key = (item["document_id"], item["page"])
        if key in seen:
            continue
        seen.add(key)
        picked.append(
            {
                "document_id": item["document_id"],
                "title": item["title"],
                "page": item["page"],
                "snippet": item["snippet"],
                "number": item["index"],
                "boxes": item.get("boxes") or [],
            }
        )
    return picked
