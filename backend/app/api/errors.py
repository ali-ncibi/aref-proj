"""Turn service-layer domain errors into HTTP responses in one place."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.errors import DomainError
from app.services.agents import AgentError
from app.services.api_keys import ApiKeyError
from app.services.auth import AuthError, OidcError
from app.services.connectors import ConnectorError
from app.services.conversation_admin import ConversationAdminError
from app.services.conversations import (
    ConversationError,
    MessageNotFoundError,
    NotAnswerError,
)
from app.services.document_preview import PreviewError
from app.services.documents import DocumentAccessError
from app.services.evaluation_admin import EvaluationAdminError
from app.services.grants_admin import GrantAdminError
from app.services.identity import IdentityError
from app.services.knowledge import KnowledgeError
from app.services.mcp_tools import McpToolError
from app.services.organization import OrganizationError
from app.services.playground import PlaygroundError
from app.services.providers import ProviderError
from app.services.public_chat import PublicChatError
from app.services.quota import QuotaError
from app.services.tenants import TenantAdminError

_STATUSES: dict[type[DomainError], tuple[Mapping[str, int], int]] = {
    AuthError: (
        {"bad_credentials": 401, "tenant_disabled": 403, "inactive": 403},
        400,
    ),
    OidcError: ({"tenant_disabled": 403, "oidc_unreachable": 502, "oidc_token": 502}, 400),
    DocumentAccessError: ({"no_grant": 403}, 404),
    TenantAdminError: (
        {"not_found": 404, "slug_taken": 409, "domain_taken": 409, "duplicate_email": 409},
        400,
    ),
    ConnectorError: ({"not_found": 404, "not_connected": 409}, 400),
    EvaluationAdminError: ({"not_found": 404, "already_running": 409}, 400),
    GrantAdminError: ({"not_found": 404, "grant_exists": 409}, 400),
    ProviderError: ({"not_found": 404}, 400),
    ApiKeyError: ({"not_found": 404}, 400),
    IdentityError: ({"not_found": 404, "limit_reached": 403, "duplicate_email": 409}, 400),
    KnowledgeError: (
        {"not_found": 404, "limit_reached": 403, "too_large": 413, "storage_failed": 502},
        400,
    ),
    ConversationAdminError: ({"not_found": 404}, 404),
    ConversationError: (
        {
            "no_grant": 403,
            "access_revoked": 403,
            "stale_conversation": 409,
            "agent_archived": 409,
        },
        404,
    ),
    AgentError: (
        {"not_found": 404, "version_not_found": 404, "limit_reached": 403},
        400,
    ),
    OrganizationError: ({"not_found": 404}, 400),
    PreviewError: (
        {"not_pdf": 400, "page_not_found": 404, "render_failed": 422, "no_text": 422},
        400,
    ),
    MessageNotFoundError: ({}, 404),
    NotAnswerError: ({}, 400),
    PublicChatError: (
        {
            "not_published": 404,
            "empty_message": 400,
            "rate_limited": 429,
            "stale_conversation": 409,
            "conversation_not_found": 404,
            "not_found": 404,
            "quota_messages": 429,
            "quota_tokens": 429,
            "limit_daily_messages": 429,
            "limit_monthly_tokens": 429,
            "limit_storage": 429,
            "limit_users": 429,
            "message_not_found": 404,
            "not_answer": 400,
        },
        502,
    ),
    QuotaError: ({}, 403),
}


def _status(exc: DomainError) -> int:
    if isinstance(exc, McpToolError):
        if exc.code == "not_found":
            return 404
        if exc.code in ("name_exists", "in_use"):
            return 409
        return 400
    if isinstance(exc, PlaygroundError):
        return 403 if exc.code.startswith(("quota_", "limit_")) else 400
    statuses, default = _STATUSES.get(type(exc), ({}, 400))
    return statuses.get(exc.code, default)


def _detail(exc: DomainError) -> dict[str, object]:
    detail: dict[str, object] = {"code": exc.code, "message": exc.message}
    if isinstance(exc, McpToolError):
        if exc.agents is not None:
            detail["agents"] = exc.agents
        if exc.tools is not None:
            detail["tools"] = [
                {"name": item.name, "agents": item.agents} for item in exc.tools
            ]
    return detail


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    error = exc if isinstance(exc, DomainError) else DomainError("error", str(exc))
    return JSONResponse(
        status_code=_status(error),
        content={"detail": _detail(error)},
        headers=error.headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    """Map every DomainError raised by a service to its HTTP status."""
    app.add_exception_handler(DomainError, domain_error_handler)
