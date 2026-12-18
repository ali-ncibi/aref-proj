"""Provider kinds, vendor presets and the rules that make a provider complete.

The Providers page is the single source of truth for provider settings. This
module lists the vendors the UI can offer and checks that a saved row has every
field the app needs to call it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.llm.errors import ProviderNotConfigured

PROVIDER_KINDS: tuple[str, ...] = ("llm", "embedding", "web_search", "reranker")

KIND_LABELS: dict[str, str] = {
    "llm": "LLM",
    "embedding": "Embedding",
    "web_search": "Web search",
    "reranker": "Reranker",
}

FIELD_LABELS: dict[str, str] = {
    "kind": "kind",
    "vendor": "vendor",
    "base_url": "base URL",
    "model": "model",
    "api_key": "API key",
    "embedding_dim": "embedding size",
    "input_price": "input price",
    "output_price": "output price",
    "headers": "custom headers",
    "min_interval": "minimum interval",
}

# Auth headers belong to the API key field. Custom headers stay plain JSONB, so
# they must not hold secrets.
SECRET_HEADER_NAMES = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
        "api_key",
        "x-auth-token",
    }
)


@dataclass(frozen=True)
class VendorSpec:
    id: str
    label: str
    base_url: str = ""
    default_model: str = ""


@dataclass(frozen=True)
class ProviderSnapshot:
    """A provider row copied out of a session for tools that run after it closes."""

    kind: str
    vendor: str
    base_url: str
    model: str
    api_key_encrypted: str | None
    embedding_dim: int | None
    input_price: float | None
    output_price: float | None
    extra: dict[str, Any]
    id: str = ""


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def snapshot_provider(provider: Any) -> ProviderSnapshot | None:
    if provider is None:
        return None
    if isinstance(provider, ProviderSnapshot):
        return provider
    return ProviderSnapshot(
        id=str(getattr(provider, "id", "") or ""),
        kind=_text(getattr(provider, "kind", "")),
        vendor=_text(getattr(provider, "vendor", "")),
        base_url=_text(getattr(provider, "base_url", "")),
        model=_text(getattr(provider, "model", "")),
        api_key_encrypted=getattr(provider, "api_key_encrypted", None),
        embedding_dim=getattr(provider, "embedding_dim", None),
        input_price=getattr(provider, "input_price", None),
        output_price=getattr(provider, "output_price", None),
        extra=dict(getattr(provider, "extra", None) or {}),
    )


VENDORS: dict[str, tuple[VendorSpec, ...]] = {
    # All LLM and embedding vendors here use the OpenAI-compatible API. Add a
    # branch in app/llm/gateway.py or embeddings.py for another protocol.
    "llm": (
        VendorSpec("mistral", "Mistral", "https://api.mistral.ai/v1", "mistral-small-latest"),
        VendorSpec("openai", "OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
        VendorSpec("anthropic", "Anthropic", "https://api.anthropic.com/v1", "claude-sonnet-4-5"),
        VendorSpec(
            "google",
            "Google Gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "gemini-2.5-flash",
        ),
        VendorSpec(
            "openrouter",
            "OpenRouter",
            "https://openrouter.ai/api/v1",
            "openai/gpt-4o-mini",
        ),
        VendorSpec("groq", "Groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
        VendorSpec("custom", "Other (OpenAI-compatible)"),
    ),
    "embedding": (
        VendorSpec("mistral", "Mistral", "https://api.mistral.ai/v1", "codestral-embed"),
        VendorSpec("openai", "OpenAI", "https://api.openai.com/v1", "text-embedding-3-small"),
        VendorSpec(
            "google",
            "Google Gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "gemini-embedding-001",
        ),
        VendorSpec("custom", "Other (OpenAI-compatible)"),
    ),
    "web_search": (
        VendorSpec("tavily", "Tavily", "https://api.tavily.com/search"),
        VendorSpec(
            "brave",
            "Brave",
            "https://api.search.brave.com/res/v1/web/search",
        ),
        VendorSpec("searxng", "SearXNG", "http://searxng:8080/search"),
        VendorSpec("serper", "Serper", "https://google.serper.dev/search"),
    ),
    # To add a vendor: add its VendorSpec here, then add an adapter in
    # app/llm/rerank.py.
    "reranker": (
        VendorSpec(
            "cohere",
            "Cohere",
            "https://api.cohere.com/v2/rerank",
            "rerank-v5.0-fast",
        ),
        VendorSpec(
            "jev",
            "Jev (TypeSafe)",
            "https://api.typesafe.ai/v1/systemone",
            "jev-latest",
        ),
        # jevtypesafeai.com is an independent host with its own jv_live_ keys.
        VendorSpec(
            "jev_hosted",
            "Jev (jevtypesafeai.com)",
            "https://jevtypesafeai.com/api/v1/decide",
            "jev-latest",
        ),
    ),
}


def vendor_specs(kind: str) -> tuple[VendorSpec, ...]:
    return VENDORS.get(kind, ())


def find_vendor(kind: str, vendor: str) -> VendorSpec | None:
    for spec in vendor_specs(kind):
        if spec.id == vendor:
            return spec
    return None


def _valid_headers(extra: dict[str, Any]) -> bool:
    headers = extra.get("headers")
    if headers is None:
        return True
    if not isinstance(headers, dict):
        return False
    for key, value in headers.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(value, str):
            return False
        if key.strip().lower() in SECRET_HEADER_NAMES:
            return False
    return True


def _valid_min_interval(extra: dict[str, Any]) -> bool:
    value = extra.get("min_interval")
    if value is None or value == "":
        return True
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def provider_problems(provider: Any) -> list[str]:
    """Return the internal field names that keep this provider from working."""
    kind = _text(getattr(provider, "kind", ""))
    vendor = _text(getattr(provider, "vendor", ""))
    problems: list[str] = []
    if kind not in PROVIDER_KINDS:
        problems.append("kind")
    if not vendor or find_vendor(kind, vendor) is None:
        problems.append("vendor")
    if not _text(getattr(provider, "base_url", "")):
        problems.append("base_url")
    if kind in ("llm", "embedding", "reranker") and not _text(getattr(provider, "model", "")):
        problems.append("model")
    if not getattr(provider, "api_key_encrypted", None):
        problems.append("api_key")
    if kind == "llm":
        if getattr(provider, "input_price", None) is None:
            problems.append("input_price")
        if getattr(provider, "output_price", None) is None:
            problems.append("output_price")
    elif kind == "embedding":
        if getattr(provider, "embedding_dim", None) is None:
            problems.append("embedding_dim")
        if getattr(provider, "input_price", None) is None:
            problems.append("input_price")
    extra = getattr(provider, "extra", None)
    if kind == "reranker" and isinstance(extra, dict):
        if not _valid_headers(extra):
            problems.append("headers")
        if not _valid_min_interval(extra):
            problems.append("min_interval")
    return problems


def missing_labels(provider: Any) -> list[str]:
    return [FIELD_LABELS.get(key, key) for key in provider_problems(provider)]


def require_provider_configured(provider: Any, kind: str) -> VendorSpec:
    """Raise with a clear message when a provider row cannot be used."""
    label = KIND_LABELS.get(kind, kind)
    if provider is None:
        raise ProviderNotConfigured(
            f"The {label} provider is not configured yet. "
            "Ask an admin to configure it in Admin \u2192 Providers."
        )
    actual_kind = _text(getattr(provider, "kind", ""))
    if actual_kind != kind:
        raise ProviderNotConfigured(
            f"The {label} provider row has a different kind ({actual_kind or 'empty'}). "
            "Ask an admin to check Admin \u2192 Providers."
        )
    problems = provider_problems(provider)
    if problems:
        missing = ", ".join(FIELD_LABELS.get(key, key) for key in problems)
        raise ProviderNotConfigured(
            f"The {label} provider is not configured yet (missing or invalid: {missing}). "
            "Ask an admin to finish it in Admin \u2192 Providers."
        )
    spec = find_vendor(kind, _text(getattr(provider, "vendor", "")))
    if spec is None:  # pragma: no cover - provider_problems already checks this
        raise ProviderNotConfigured(
            f"The {label} provider has an unknown vendor. "
            "Ask an admin to choose one in Admin \u2192 Providers."
        )
    return spec
