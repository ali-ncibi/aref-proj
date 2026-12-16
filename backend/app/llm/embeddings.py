from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig
from app.llm.errors import ProviderNotConfigured
from app.llm.vendors import require_provider_configured

log = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    pass


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    # Input tokens billed by the provider. Estimated only when the response has no usage.
    tokens: int = 0
    estimated: bool = False


def _estimate_tokens(texts: list[str]) -> int:
    """A rough count for providers that do not report usage. About four characters per token."""
    return sum(max(1, len(text) // 4) for text in texts)


def _endpoint(provider: ProviderConfig) -> str:
    base = provider.base_url.strip().rstrip("/")
    return f"{base}/embeddings"


async def embed_texts(provider: ProviderConfig, texts: list[str]) -> EmbeddingResult:
    """Embed texts through the provider's OpenAI-compatible endpoint and keep the token usage."""
    require_provider_configured(provider, "embedding")
    if not texts:
        return EmbeddingResult(vectors=[])

    api_key = decrypt_secret(provider.api_key_encrypted)
    if not api_key:
        raise ProviderNotConfigured(
            "The embedding provider API key could not be read. "
            "Ask an admin to save it again in Admin \u2192 Providers."
        )
    try:
        async with httpx.AsyncClient(
            timeout=settings.llm_timeout, proxy=settings.outbound_proxy or None
        ) as client:
            response = await client.post(
                _endpoint(provider),
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": provider.model, "input": texts},
            )
    except httpx.HTTPError as exc:
        raise EmbeddingError(f"The embedding provider could not be reached: {exc}") from exc

    if response.status_code >= 400:
        raise EmbeddingError(
            f"The embedding provider returned {response.status_code}: {response.text[:300]}"
        )
    payload = response.json()
    rows = sorted(payload.get("data") or [], key=lambda row: row.get("index", 0))
    if len(rows) != len(texts):
        raise EmbeddingError("The embedding provider returned a different number of vectors.")

    usage = payload.get("usage") or {}
    tokens = int(usage.get("prompt_tokens") or usage.get("total_tokens") or 0)
    estimated = False
    if tokens <= 0:
        tokens = _estimate_tokens(texts)
        estimated = True
        log.info("embedding usage missing; estimated %s tokens", tokens)
    return EmbeddingResult(
        vectors=[list(row["embedding"]) for row in rows],
        tokens=tokens,
        estimated=estimated,
    )
