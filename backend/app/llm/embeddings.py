"""Embedding calls through the same LangChain provider path as chat."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from langchain_openai import OpenAIEmbeddings

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig
from app.llm.errors import ProviderNotConfigured
from app.llm.vendors import ProviderSnapshot, require_provider_configured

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


def _embedding_model(provider: ProviderConfig | ProviderSnapshot) -> OpenAIEmbeddings:
    require_provider_configured(provider, "embedding")
    api_key = decrypt_secret(provider.api_key_encrypted)
    if not api_key:
        raise ProviderNotConfigured(
            "The embedding provider API key could not be read. "
            "Ask an admin to save it again in Admin \u2192 Providers."
        )
    return OpenAIEmbeddings(
        model=provider.model.strip(),
        base_url=provider.base_url.strip(),
        api_key=api_key,
        timeout=settings.llm_timeout,
        max_retries=settings.llm_max_retries,
        openai_proxy=settings.outbound_proxy or None,
        # Send the input as-is, like other OpenAI-compatible embedding servers expect.
        check_embedding_ctx_length=False,
    )


async def embed_texts(
    provider: ProviderConfig | ProviderSnapshot, texts: list[str]
) -> EmbeddingResult:
    """Embed texts through the configured vendor and estimate token usage."""
    require_provider_configured(provider, "embedding")
    if not texts:
        return EmbeddingResult(vectors=[])
    model = _embedding_model(provider)
    try:
        vectors = await model.aembed_documents(texts)
    except ProviderNotConfigured:
        raise
    except Exception as exc:
        raise EmbeddingError(
            f"The embedding provider could not be reached: {exc}"
        ) from exc
    if len(vectors) != len(texts):
        raise EmbeddingError("The embedding provider returned a different number of vectors.")
    tokens = _estimate_tokens(texts)
    log.info("embedding usage estimated as %s tokens", tokens)
    return EmbeddingResult(
        vectors=[list(vector) for vector in vectors],
        tokens=tokens,
        estimated=True,
    )
