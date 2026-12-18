"""Vendor rerank adapters.

The reranker row in Admin -> Providers is the only source of the vendor, URL,
model, key, custom headers and call pacing. A call retries, then raises
RerankError so the run fails; it never falls back to another ranking or to env.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig
from app.llm.errors import ProviderNotConfigured, RerankError
from app.llm.vendors import (
    SECRET_HEADER_NAMES,
    ProviderSnapshot,
    require_provider_configured,
)


@dataclass
class _Pacer:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_call_at: float = 0.0


# Each provider row has its own gate, so one tenant's trial key cannot delay another.
_pacers: dict[str, _Pacer] = {}


def _pacer_for(provider: Any) -> _Pacer:
    ident = str(getattr(provider, "id", "") or "")
    key = ident or "|".join(
        str(getattr(provider, name, "") or "")
        for name in ("kind", "vendor", "base_url", "model")
    )
    pacer = _pacers.get(key)
    if pacer is None:
        pacer = _Pacer()
        _pacers[key] = pacer
    return pacer


@dataclass(frozen=True)
class RerankRequest:
    url: str
    payload: dict[str, Any]
    # Positions of the documents in this request, in the order sent.
    indices: tuple[int, ...]


Provider = ProviderConfig | ProviderSnapshot
Builder = Callable[[Provider, str, list[str]], list[RerankRequest]]
Parser = Callable[[dict[str, Any], tuple[int, ...]], list[tuple[int, float]]]


@dataclass(frozen=True)
class RerankAdapter:
    build: Builder
    parse: Parser


def _cohere_build(provider: Provider, query: str, documents: list[str]) -> list[RerankRequest]:
    return [
        RerankRequest(
            url=provider.base_url.strip(),
            payload={
                "model": provider.model.strip(),
                "query": query,
                "documents": documents,
                "top_n": len(documents),
            },
            indices=tuple(range(len(documents))),
        )
    ]


def _cohere_parse(data: dict[str, Any], indices: tuple[int, ...]) -> list[tuple[int, float]]:
    count = len(indices)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list) or len(results) != count:
        raise RerankError("Cohere rerank returned an unexpected result count.")
    ranked: list[tuple[int, float]] = []
    seen: set[int] = set()
    for item in results:
        if not isinstance(item, dict):
            raise RerankError("Cohere rerank returned an invalid result.")
        index = item.get("index")
        score = item.get("relevance_score")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or index < 0
            or index >= count
            or index in seen
            or not isinstance(score, (int, float))
            or isinstance(score, bool)
        ):
            raise RerankError("Cohere rerank returned an invalid result item.")
        seen.add(index)
        ranked.append((indices[index], float(score)))
    return ranked


# Jev (TypeSafe System One) has a 64k-token request limit. Send listwise groups
# well below it: the query and documents sit in state, with one Noul question
# per document. The prompt mirrors the jev-reranker library's ranking preset.
_JEV_BATCH_CHARS = 24_000
_JEV_ITEM_OVERHEAD = 512
_JEV_INSTRUCTIONS = (
    "Does {document} help answer `query`? Prefer passages with the specific facts needed."
)
_JEV_CRITERIA = {
    "true": "Contains specific information that answers or is necessary for answering the query",
    "false": "Unrelated, only tangentially related, or lacks the needed facts",
}


def _jev_request(
    provider: Provider, query: str, documents: list[str], indices: list[int]
) -> RerankRequest:
    payload = {
        "model": provider.model.strip(),
        "state": {
            "query": query,
            "documents": {f"doc_{index}": documents[index] for index in indices},
        },
        "questions": {
            f"doc_{index}": {
                "type": "noul",
                "instructions": _JEV_INSTRUCTIONS.format(
                    document=f"`documents.doc_{index}`"
                ),
                "criteria": _JEV_CRITERIA,
            }
            for index in indices
        },
    }
    return RerankRequest(provider.base_url.strip(), payload, tuple(indices))


def _jev_build(provider: Provider, query: str, documents: list[str]) -> list[RerankRequest]:
    requests: list[RerankRequest] = []
    batch: list[int] = []
    size = 0
    for index, document in enumerate(documents):
        cost = len(document) + _JEV_ITEM_OVERHEAD
        if batch and size + cost > _JEV_BATCH_CHARS:
            requests.append(_jev_request(provider, query, documents, batch))
            batch = []
            size = 0
        batch.append(index)
        size += cost
    if batch:
        requests.append(_jev_request(provider, query, documents, batch))
    return requests


def _jev_parse(data: dict[str, Any], indices: tuple[int, ...]) -> list[tuple[int, float]]:
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(answers, dict):
        raise RerankError("Jev rerank returned no answers.")
    ranked: list[tuple[int, float]] = []
    for index in indices:
        answer = answers.get(f"doc_{index}")
        if not isinstance(answer, dict) or answer.get("type") != "noul":
            raise RerankError("Jev rerank returned an invalid answer.")
        score = answer.get("noul")
        if (
            not isinstance(score, (int, float))
            or isinstance(score, bool)
            or not 0 <= score <= 1
        ):
            raise RerankError("Jev rerank returned an invalid score.")
        ranked.append((index, float(score)))
    return ranked


# Add new vendors here and a VendorSpec in app/llm/vendors.py.
_JEV_ADAPTER = RerankAdapter(_jev_build, _jev_parse)
ADAPTERS: dict[str, RerankAdapter] = {
    "cohere": RerankAdapter(_cohere_build, _cohere_parse),
    "jev": _JEV_ADAPTER,
    "jev_hosted": _JEV_ADAPTER,
}


def _headers(provider: Any) -> dict[str, str]:
    api_key = decrypt_secret(provider.api_key_encrypted)
    if not api_key:
        raise ProviderNotConfigured(
            "The reranker provider API key could not be read. "
            "Ask an admin to save it again in Admin \u2192 Providers."
        )
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    extra = provider.extra if isinstance(provider.extra, dict) else {}
    custom = extra.get("headers")
    if isinstance(custom, dict):
        for key, value in custom.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            name = key.strip()
            if name and name.lower() not in SECRET_HEADER_NAMES:
                headers[name] = value
    return headers


def _retry_delay(response: httpx.Response, attempt: int, interval: float) -> float:
    header = response.headers.get("retry-after", "").strip()
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    return max(2.0, interval) * (attempt + 1)


async def rerank(
    provider: ProviderConfig | ProviderSnapshot | None, query: str, documents: list[str]
) -> list[tuple[int, float]]:
    """Rank documents through the configured vendor. Retries, then raises RerankError."""
    spec = require_provider_configured(provider, "reranker")
    assert provider is not None
    adapter = ADAPTERS.get(spec.id)
    if adapter is None:
        raise RerankError(f"The reranker vendor '{spec.label}' is not supported yet.")
    if not documents:
        return []

    requests = adapter.build(provider, query, documents)
    headers = _headers(provider)
    extra = provider.extra if isinstance(provider.extra, dict) else {}
    interval = max(0.0, float(extra.get("min_interval") or 0.0))
    attempts = max(1, settings.rag_rerank_max_retries + 1)
    pacer = _pacer_for(provider)
    ranked: list[tuple[int, float]] = []

    async with pacer.lock:
        async with httpx.AsyncClient(
            timeout=settings.rag_rerank_timeout, proxy=settings.outbound_proxy or None
        ) as client:
            for request in requests:
                for attempt in range(attempts):
                    wait = pacer.next_call_at - time.monotonic()
                    if wait > 0:
                        await asyncio.sleep(wait)
                    pacer.next_call_at = time.monotonic() + interval
                    try:
                        response = await client.post(
                            request.url, headers=headers, json=request.payload
                        )
                    except httpx.HTTPError as exc:
                        if attempt + 1 < attempts:
                            pacer.next_call_at = max(
                                pacer.next_call_at,
                                time.monotonic() + max(2.0, interval) * (attempt + 1),
                            )
                            continue
                        raise RerankError(
                            f"The reranker provider could not be reached: {exc}"
                        ) from exc

                    retryable = response.status_code == 429 or response.status_code >= 500
                    if retryable and attempt + 1 < attempts:
                        delay = _retry_delay(response, attempt, interval)
                        pacer.next_call_at = max(pacer.next_call_at, time.monotonic() + delay)
                        continue
                    if response.status_code >= 400:
                        raise RerankError(
                            f"The reranker provider returned {response.status_code}: "
                            f"{response.text[:200]}"
                        )
                    try:
                        data = response.json()
                    except ValueError as exc:
                        raise RerankError(
                            "The reranker provider returned invalid JSON."
                        ) from exc
                    ranked.extend(adapter.parse(data, request.indices))
                    break
                else:
                    raise RerankError("The reranker provider failed after retrying.")
    return ranked
