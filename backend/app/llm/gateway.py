"""LLM gateway: builds LangChain model objects from the tenant's provider rows."""

from __future__ import annotations

from langchain_openai import ChatOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig
from app.llm.embeddings import embed_texts
from app.llm.errors import ProviderNotConfigured
from app.llm.vendors import require_provider_configured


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
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ChatOpenAI:
        return await self.chat_model_for(
            await self.provider("llm"), model_name, temperature, max_tokens
        )

    async def chat_model_for(
        self,
        provider: ProviderConfig,
        model_name: str | None = None,
        temperature: float = 0.2,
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
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens or settings.max_output_tokens,
            timeout=settings.llm_timeout,
            max_retries=settings.llm_max_retries,
            # Custom OpenAI-compatible servers get no usage chunk unless we ask.
            stream_usage=True,
        )

    async def embeddings_for(self, provider: ProviderConfig) -> list[float]:
        result = await embed_texts(provider, ["aref connectivity test"])
        return result.vectors[0]
