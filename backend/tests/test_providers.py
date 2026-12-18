from types import SimpleNamespace
from typing import Any

import pytest

import app.adapters.llm.web_search as web_search_module
from app.adapters.llm.errors import ProviderNotConfigured
from app.adapters.llm.vendors import (
    PROVIDER_KINDS,
    missing_labels,
    provider_problems,
    require_provider_configured,
    snapshot_provider,
    vendor_specs,
)
from app.adapters.llm.web_search import run_web_search


def make_provider(**overrides: Any) -> Any:
    values: dict[str, Any] = {
        "id": "provider-1",
        "kind": "llm",
        "vendor": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest",
        "api_key_encrypted": "key",
        "embedding_dim": None,
        "input_price": 0.15,
        "output_price": 0.3,
        "extra": {},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_every_kind_has_vendor_presets() -> None:
    for kind in PROVIDER_KINDS:
        assert vendor_specs(kind)


def test_complete_provider_passes_for_each_kind() -> None:
    llm = make_provider()
    embedding = make_provider(
        kind="embedding", model="codestral-embed", embedding_dim=1536, output_price=None
    )
    search = make_provider(
        kind="web_search", vendor="searxng", base_url="http://searxng:8080/search", model=""
    )
    reranker = make_provider(
        kind="reranker",
        vendor="cohere",
        base_url="https://api.cohere.com/v2/rerank",
        model="rerank-v5.0-fast",
        input_price=None,
        output_price=None,
        extra={"min_interval": 6.5, "headers": {"X-Tenant": "acme"}},
    )
    for provider, kind in (
        (llm, "llm"),
        (embedding, "embedding"),
        (search, "web_search"),
        (reranker, "reranker"),
    ):
        assert provider_problems(provider) == []
        assert missing_labels(provider) == []
        assert require_provider_configured(provider, kind).id == provider.vendor


def test_missing_fields_are_reported_for_each_kind() -> None:
    assert provider_problems(make_provider(api_key_encrypted=None)) == ["api_key"]
    assert provider_problems(make_provider(input_price=None)) == ["input_price"]
    assert provider_problems(make_provider(output_price=None)) == ["output_price"]
    assert provider_problems(
        make_provider(
            kind="embedding",
            model="codestral-embed",
            embedding_dim=None,
            output_price=None,
        )
    ) == ["embedding_dim"]
    assert provider_problems(
        make_provider(kind="web_search", vendor="tavily", model="", api_key_encrypted=None)
    ) == ["api_key"]
    assert provider_problems(
        make_provider(
            kind="reranker",
            vendor="cohere",
            model="rerank-v5.0-fast",
            extra={"headers": [], "min_interval": "fast"},
        )
    ) == ["headers", "min_interval"]


def test_jev_reranker_routes_are_offered_and_valid() -> None:
    specs = {spec.id: spec for spec in vendor_specs("reranker")}
    assert specs["jev"].base_url == "https://api.typesafe.ai/v1/systemone"
    assert specs["jev_hosted"].base_url == "https://jevtypesafeai.com/api/v1/decide"
    for vendor in ("jev", "jev_hosted"):
        provider = make_provider(
            kind="reranker",
            vendor=vendor,
            base_url=specs[vendor].base_url,
            model=specs[vendor].default_model,
            input_price=None,
            output_price=None,
        )
        assert provider_problems(provider) == []
        assert require_provider_configured(provider, "reranker").id == vendor


def test_custom_headers_reject_secret_names() -> None:
    for name in ("Authorization", "X-API-Key", "Cookie"):
        provider = make_provider(
            kind="reranker",
            vendor="cohere",
            base_url="https://api.cohere.com/v2/rerank",
            model="rerank-v5.0-fast",
            extra={"headers": {name: "secret"}},
        )
        assert provider_problems(provider) == ["headers"]


def test_unknown_vendor_is_a_problem() -> None:
    assert provider_problems(make_provider(vendor="unknown")) == ["vendor"]
    with pytest.raises(ProviderNotConfigured):
        require_provider_configured(make_provider(vendor="unknown"), "llm")


def test_wrong_kind_is_rejected() -> None:
    embedding = make_provider(
        kind="embedding", model="codestral-embed", embedding_dim=1536, output_price=None
    )
    with pytest.raises(ProviderNotConfigured, match="different kind"):
        require_provider_configured(embedding, "llm")


def test_snapshot_copies_provider_values_from_a_closed_session() -> None:
    provider = make_provider(kind="reranker", vendor="cohere", extra={"min_interval": 6.5})
    snap = snapshot_provider(provider)
    assert snap is not None
    assert snap.id == "provider-1"
    assert snap.kind == "reranker"
    assert snap.extra == {"min_interval": 6.5}
    provider.base_url = "changed"
    assert snap.base_url == "https://api.mistral.ai/v1"
    assert snapshot_provider(snap) is snap
    assert snapshot_provider(None) is None


async def test_web_search_key_read_failure_is_a_provider_error(monkeypatch: Any) -> None:
    provider = make_provider(
        kind="web_search", vendor="searxng", base_url="http://searxng:8080/search", model=""
    )
    monkeypatch.setattr(web_search_module, "decrypt_secret", lambda _value: None)
    with pytest.raises(ProviderNotConfigured):
        await run_web_search(provider, "test")


def test_provider_api_has_fixed_rows_without_create_or_delete() -> None:
    from app.main import app

    paths = app.openapi()["paths"]
    assert "get" in paths["/api/admin/providers"]
    assert "post" not in paths["/api/admin/providers"]
    assert "delete" not in paths["/api/admin/providers/{provider_id}"]
    assert "patch" in paths["/api/admin/providers/{provider_id}"]
    assert "post" in paths["/api/admin/providers/{provider_id}/test"]
    assert "post" in paths["/api/admin/providers/{provider_id}/clear"]
    assert "get" in paths["/api/admin/providers/vendors"]
