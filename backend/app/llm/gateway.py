"""LLM gateway: one access point for every provider call."""

from __future__ import annotations

from langchain_openai import ChatOpenAI
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.http import httpx_client
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig
from app.llm.embeddings import EmbeddingResult, embed_texts
from app.llm.errors import ProviderNotConfigured
from app.llm.rerank import rerank
from app.llm.vendors import ProviderSnapshot, require_provider_configured
from app.llm.web_search import Result as SearchResult
from app.llm.web_search import run_web_search

ProviderLike = ProviderConfig | ProviderSnapshot | None


class LLMGateway:
    """One gateway per request or job. It never holds a model in global state."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def provider_row(self, kind: str) -> ProviderConfig | None:
        """Return the fixed row of one kind, even when it is still empty."""
        return await self.db.scalar(
            select(ProviderConfig).where(ProviderConfig.kind == kind).limit(1)
        )

    async def provider(self, kind: str) -> ProviderConfig:
        row = await self.provider_row(kind)
        require_provider_configured(row, kind)
        assert row is not None
        return row

    async def chat_model(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ChatOpenAI:
        return await self.chat_model_for(
            await self.provider("llm"), model_name, temperature, max_tokens
        )

    async def chat_model_for(
        self,
        provider: ProviderConfig,
        model_name: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ChatOpenAI:
        require_provider_configured(provider, "llm")
        api_key = decrypt_secret(provider.api_key_encrypted)
        if not api_key:
            raise ProviderNotConfigured(
                "The LLM provider API key could not be read. "
                "Ask an admin to save it again in Admin \u2192 Providers."
            )
        return ChatOpenAI(
            model=(model_name or provider.model).strip(),
            base_url=provider.base_url.strip(),
            api_key=SecretStr(api_key),
            temperature=settings.default_temperature if temperature is None else temperature,
            max_completion_tokens=max_tokens or settings.max_output_tokens,
            timeout=settings.llm_timeout,
            max_retries=settings.llm_max_retries,
            http_async_client=httpx_client(timeout=settings.llm_timeout),
            # Custom OpenAI-compatible servers get no usage chunk unless we ask.
            stream_usage=True,
        )

    async def embed(self, provider: ProviderLike, texts: list[str]) -> EmbeddingResult:
        require_provider_configured(provider, "embedding")
        assert provider is not None
        return await embed_texts(provider, texts)

    async def embeddings_for(self, provider: ProviderConfig) -> list[float]:
        result = await self.embed(provider, ["aref connectivity test"])
        return result.vectors[0]

    async def rerank(
        self, provider: ProviderLike, query: str, documents: list[str]
    ) -> list[tuple[int, float]]:
        return await rerank(provider, query, documents)

    async def web_search(
        self, provider: ProviderLike, query: str, max_results: int = 5
    ) -> list[SearchResult]:
        return await run_web_search(provider, query, max_results)
