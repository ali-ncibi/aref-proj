"""Shared domain error type for service-layer failures."""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar


class DomainError(Exception):
    """A use case failed with a stable code and message for the API layer.

    Each subclass declares how its own codes map to HTTP statuses, so the
    API layer needs no central registry of error types.
    """

    statuses: ClassVar[Mapping[str, int]] = {}
    default_status: ClassVar[int] = 400

    def __init__(
        self,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.headers = headers

    def http_status(self) -> int:
        """The HTTP status for this error, declared by the subclass."""
        return self.statuses.get(self.code, self.default_status)

    def detail(self) -> dict[str, object]:
        """The API error detail body."""
        return {"code": self.code, "message": self.message, **self.detail_extra()}

    def detail_extra(self) -> dict[str, object]:
        """Extra detail keys, e.g. the agents affected by an MCP change."""
        return {}
