"""Shared domain error type for service-layer failures."""

from __future__ import annotations


class DomainError(Exception):
    """A use case failed with a stable code and message for the API layer."""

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
