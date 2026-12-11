"""Each search format maps its reply to title, url and content."""

from types import SimpleNamespace
from typing import Any

from app.agents.tools.web_search import (
    _parse_brave,
    _parse_searxng,
    _parse_serper,
    _parse_tavily,
    search_format,
)


def _provider(extra: dict[str, Any] | None) -> Any:
    return SimpleNamespace(extra=extra or {})


def test_default_format_is_tavily() -> None:
    assert search_format(_provider(None)) == "tavily"


def test_format_from_provider_extra() -> None:
    assert search_format(_provider({"format": "searxng"})) == "searxng"


def test_tavily_shape() -> None:
    hits = _parse_tavily(
        {"results": [{"title": "T", "url": "https://a", "content": "C"}]}
    )
    assert [(h["title"], h["url"], h["content"]) for h in hits] == [("T", "https://a", "C")]


def test_brave_shape() -> None:
    hits = _parse_brave(
        {"web": {"results": [{"title": "B", "url": "https://b", "description": "D"}]}}
    )
    assert [(h["title"], h["url"], h["content"]) for h in hits] == [("B", "https://b", "D")]


def test_searxng_shape() -> None:
    hits = _parse_searxng(
        {"results": [{"title": "S", "url": "https://s", "content": "X"}]}
    )
    assert [(h["title"], h["url"], h["content"]) for h in hits] == [("S", "https://s", "X")]


def test_searxng_drops_links_without_a_host() -> None:
    hits = _parse_searxng(
        {
            "results": [
                {"title": "Bad", "url": "http:///go/v1/token", "content": "X"},
                {"title": "Good", "url": "https://en.wikipedia.org/wiki/X", "content": "Y"},
            ]
        }
    )
    assert [(h["title"], h["url"]) for h in hits] == [
        ("Good", "https://en.wikipedia.org/wiki/X")
    ]


def test_serper_shape() -> None:
    hits = _parse_serper(
        {"organic": [{"title": "G", "link": "https://g", "snippet": "N"}]}
    )
    assert [(h["title"], h["url"], h["content"]) for h in hits] == [("G", "https://g", "N")]


def test_bad_rows_are_skipped_and_missing_fields_are_safe() -> None:
    hits = _parse_tavily({"results": [{}, "junk"]})
    assert [(h["title"], h["url"], h["content"]) for h in hits] == [("Untitled", "", "")]
