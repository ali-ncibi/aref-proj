"""LLM gateway: builds LangChain model objects from instance-level provider settings."""

from __future__ import annotations

from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig


class ProviderNotConfigured(Exception):
    pass


class LLMGateway:
    """One gateway per request or job. It never holds a model in global state."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def provider(self, kind: str) -> ProviderConfig:
        stmt = (
            select(ProviderConfig)
            .where(ProviderConfig.kind == kind)
            .order_by(ProviderConfig.is_default.desc(), ProviderConfig.created_at.asc())
            .limit(1)
        )
        provider = await self.db.scalar(stmt)
        if provider is None:
            raise ProviderNotConfigured(f"No {kind} provider is configured yet.")
        return provider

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
        return ChatOpenAI(
            model=model_name or provider.model or settings.default_model,
            base_url=provider.base_url or None,
            api_key=decrypt_secret(provider.api_key_encrypted) or "not-needed",
            temperature=temperature,
            max_tokens=max_tokens or settings.max_output_tokens,
            timeout=120,
            max_retries=2,
            # Custom OpenAI-compatible servers get no usage chunk unless we ask.
            stream_usage=True,
        )

    async def embeddings(self) -> OpenAIEmbeddings:
        return await self.embeddings_model(await self.provider("embedding"))

    async def embeddings_model(self, provider: ProviderConfig) -> OpenAIEmbeddings:
        return OpenAIEmbeddings(
            model=provider.model,
            base_url=provider.base_url or None,
            api_key=decrypt_secret(provider.api_key_encrypted) or "not-needed",
            # OpenAI-compatible servers often reject pre-tokenized input.
            check_embedding_ctx_length=False,
        )

    async def embeddings_for(self, provider: ProviderConfig) -> list[float]:
        model = await self.embeddings_model(provider)
        return await model.aembed_query("aref connectivity test")

    async def search_provider(self) -> ProviderConfig | None:
        return await self.db.scalar(
            select(ProviderConfig)
            .where(ProviderConfig.kind == "search")
            .order_by(ProviderConfig.is_default.desc())
            .limit(1)
        )
