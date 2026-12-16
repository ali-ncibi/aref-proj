import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

import app.llm.rerank as rerank_module
from app.core.config import settings
from app.llm.errors import ProviderNotConfigured, RerankError
from app.llm.rerank import _cohere_build, _cohere_parse, _headers, rerank


class FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload: Any = None,
        *,
        headers: dict[str, str] | None = None,
        text: str = "",
        bad_json: bool = False,
    ) -> None:
        self.status_code = status_code
        self.payload = payload
        self.headers = headers or {}
        self.text = text
        self.bad_json = bad_json

    def json(self) -> Any:
        if self.bad_json:
            raise ValueError("not json")
        return self.payload


class FakeClient:
    def __init__(self, responses: list[FakeResponse | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    async def post(
        self, url: str, *, headers: dict[str, str] | None = None, json: Any = None
    ) -> FakeResponse:
        self.calls.append({"url": url, "headers": headers or {}, "json": json})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_provider(**overrides: Any) -> Any:
    values: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "kind": "reranker",
        "vendor": "cohere",
        "base_url": "https://api.cohere.com/v2/rerank",
        "model": "rerank-v5.0-fast",
        "api_key_encrypted": "encrypted",
        "embedding_dim": None,
        "input_price": None,
        "output_price": None,
        "extra": {"min_interval": 0},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def install_http(monkeypatch: Any, responses: list[FakeResponse | Exception]) -> FakeClient:
    client = FakeClient(responses)
    monkeypatch.setattr(rerank_module.httpx, "AsyncClient", lambda *args, **kwargs: client)
    monkeypatch.setattr(rerank_module, "decrypt_secret", lambda _value: "test-key")

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(rerank_module.asyncio, "sleep", no_sleep)
    return client


def test_cohere_build_uses_provider_row() -> None:
    provider = make_provider(base_url=" https://api.cohere.com/v2/rerank ", model=" model ")
    request = _cohere_build(provider, "question", ["a", "b"])
    assert request.url == "https://api.cohere.com/v2/rerank"
    assert request.payload == {
        "model": "model",
        "query": "question",
        "documents": ["a", "b"],
        "top_n": 2,
    }


def test_cohere_parse_accepts_valid_and_rejects_bad_results() -> None:
    ranked = _cohere_parse(
        {"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]},
        2,
    )
    assert ranked == [(1, 0.9), (0, 0.1)]
    for payload in (
        None,
        {"results": [{"index": 0, "relevance_score": 0.1}]},
        {"results": [{"index": 2, "relevance_score": 0.1}, {"index": 0, "relevance_score": 0.2}]},
        {"results": [{"index": 0, "relevance_score": 0.1}, {"index": 0, "relevance_score": 0.2}]},
        {"results": [{"index": 0, "relevance_score": True}, {"index": 1, "relevance_score": 0.2}]},
        {"results": ["junk", {"index": 1, "relevance_score": 0.2}]},
    ):
        with pytest.raises(RerankError):
            _cohere_parse(payload, 2)  # type: ignore[arg-type]


def test_headers_keep_api_key_and_skip_secret_custom_headers(monkeypatch: Any) -> None:
    monkeypatch.setattr(rerank_module, "decrypt_secret", lambda _value: "test-key")
    provider = make_provider(
        extra={
            "headers": {
                "Authorization": "Bearer fake",
                "X-Tenant": "acme",
            }
        }
    )
    headers = _headers(provider)
    assert headers["Authorization"] == "Bearer test-key"
    assert headers["X-Tenant"] == "acme"
    monkeypatch.setattr(rerank_module, "decrypt_secret", lambda _value: None)
    with pytest.raises(ProviderNotConfigured):
        _headers(provider)


async def test_rerank_success_sends_request_and_returns_scores(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "rag_rerank_max_retries", 1)
    client = install_http(
        monkeypatch,
        [
            FakeResponse(
                200,
                {
                    "results": [
                        {"index": 1, "relevance_score": 0.8},
                        {"index": 0, "relevance_score": 0.2},
                    ]
                },
            )
        ],
    )
    provider = make_provider(extra={"headers": {"X-Tenant": "acme"}, "min_interval": 0})
    result = await rerank(provider, "question", ["first", "second"])
    assert result == [(1, 0.8), (0, 0.2)]
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["url"] == "https://api.cohere.com/v2/rerank"
    assert call["headers"]["Authorization"] == "Bearer test-key"
    assert call["headers"]["X-Tenant"] == "acme"
    assert call["json"]["documents"] == ["first", "second"]


async def test_rerank_retries_429_then_succeeds(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "rag_rerank_max_retries", 1)
    client = install_http(
        monkeypatch,
        [
            FakeResponse(429, headers={"retry-after": "0"}, text="rate limited"),
            FakeResponse(200, {"results": [{"index": 0, "relevance_score": 0.5}]}),
        ],
    )
    result = await rerank(make_provider(), "question", ["only"])
    assert result == [(0, 0.5)]
    assert len(client.calls) == 2


async def test_rerank_fails_after_retries_without_fallback(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "rag_rerank_max_retries", 1)
    client = install_http(
        monkeypatch,
        [
            FakeResponse(429, headers={"retry-after": "0"}, text="rate limited"),
            FakeResponse(500, text="server error"),
        ],
    )
    with pytest.raises(RerankError, match="returned 500"):
        await rerank(make_provider(), "question", ["only"])
    assert len(client.calls) == 2


async def test_rerank_does_not_retry_a_client_error(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "rag_rerank_max_retries", 2)
    client = install_http(monkeypatch, [FakeResponse(401, text="bad key")])
    with pytest.raises(RerankError, match="returned 401"):
        await rerank(make_provider(), "question", ["only"])
    assert len(client.calls) == 1


async def test_rerank_retries_network_error_then_succeeds(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "rag_rerank_max_retries", 1)
    client = install_http(
        monkeypatch,
        [
            httpx.ConnectError("down"),
            FakeResponse(200, {"results": [{"index": 0, "relevance_score": 0.5}]}),
        ],
    )
    result = await rerank(make_provider(), "question", ["only"])
    assert result == [(0, 0.5)]
    assert len(client.calls) == 2


async def test_rerank_rejects_invalid_json_and_missing_provider(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "rag_rerank_max_retries", 0)
    install_http(monkeypatch, [FakeResponse(200, bad_json=True)])
    with pytest.raises(RerankError, match="invalid JSON"):
        await rerank(make_provider(), "question", ["only"])
    with pytest.raises(ProviderNotConfigured):
        await rerank(None, "question", ["only"])
