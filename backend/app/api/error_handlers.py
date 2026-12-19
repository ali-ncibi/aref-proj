"""Turn domain errors into HTTP responses.

Each error class declares its own status mapping (see app.core.errors), so
this handler stays generic and new error types need no registration here.
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.errors import DomainError


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    error = exc if isinstance(exc, DomainError) else DomainError("error", str(exc))
    return JSONResponse(
        status_code=error.http_status(),
        content={"detail": error.detail()},
        headers=error.headers,
    )
