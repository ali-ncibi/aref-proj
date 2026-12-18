"""Map service-layer domain errors to HTTP responses."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import HTTPException

from app.core.errors import DomainError


def to_http(
    exc: DomainError, statuses: Mapping[str, int], default: int = 400
) -> HTTPException:
    """Build the API error response for one domain error and its status map."""
    return HTTPException(
        status_code=statuses.get(exc.code, default),
        detail={"code": exc.code, "message": exc.message},
    )
