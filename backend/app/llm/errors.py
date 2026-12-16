from __future__ import annotations


class ProviderNotConfigured(Exception):
    """The provider row is missing a field the call needs."""


class RerankError(RuntimeError):
    """The configured reranker failed after its retries."""
