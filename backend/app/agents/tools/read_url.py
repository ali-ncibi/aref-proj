from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.agents.tools.base import ToolContext
from app.core.config import settings

SKIP_TAGS = ("script", "style", "noscript", "template", "svg")
TEXT_TYPES = ("text/html", "text/plain", "application/xhtml+xml")


class ReadUrlArgs(BaseModel):
    url: str = Field(description="The http or https URL of the page to read.")


class _PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            self._skip += 1
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def _is_private(address: str) -> bool:
    return not ipaddress.ip_address(address.split("%")[0]).is_global


async def _check_public(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only http and https URLs are allowed.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            parsed.hostname, port, type=socket.SOCK_STREAM
        )
    except socket.gaierror as exc:
        raise ValueError("This URL host could not be resolved.") from exc
    if any(_is_private(info[4][0]) for info in infos):
        raise ValueError("This URL points to a private address.")


def _to_text(html: str) -> tuple[str, str]:
    parser = _PageText()
    parser.feed(html)
    parser.close()
    title = " ".join(parser.title.split())
    text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return title, text


async def _fetch(
    client: httpx.AsyncClient, url: str
) -> tuple[str, str, str]:
    """Return (body, final url, content type). Follow redirects by hand to check each hop."""
    current = url
    for _ in range(settings.read_url_max_redirects + 1):
        await _check_public(current)
        async with client.stream(
            "GET", current, headers={"User-Agent": "Aref/0.1 (web reader)"}
        ) as response:
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise ValueError("The page redirected without a location.")
                current = urljoin(str(response.url), location)
                continue
            response.raise_for_status()
            content_type = (
                response.headers.get("content-type", "").split(";")[0].strip().lower()
            )
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > settings.read_url_max_bytes:
                    raise ValueError("The page is too large.")
                chunks.append(chunk)
            encoding = response.charset_encoding or "utf-8"
            return b"".join(chunks).decode(encoding, errors="replace"), str(
                response.url
            ), content_type
    raise ValueError("Too many redirects.")


async def read_page(url: str) -> str:
    if not url.strip():
        return "Give an http or https URL."
    try:
        async with httpx.AsyncClient(
            timeout=settings.read_url_timeout,
            follow_redirects=False,
            proxy=settings.outbound_proxy or None,
        ) as client:
            body, final_url, content_type = await _fetch(client, url.strip())
    except (ValueError, httpx.HTTPError) as exc:
        return f"Could not read this page: {exc}"

    if content_type and not any(content_type.startswith(kind) for kind in TEXT_TYPES):
        return f"This URL is not a web page ({content_type})."
    if content_type.startswith("text/plain"):
        title, text = "", re.sub(r"\s+", " ", body).strip()
    else:
        title, text = _to_text(body)
    if not text:
        return f"The page at {final_url} has no readable text."

    head = f"{title}\n{final_url}" if title else final_url
    limit = settings.read_url_max_chars
    if len(text) > limit:
        text = f"{text[:limit]}\n\n[Page cut at {limit} characters.]"
    return f"{head}\n\n{text}"


def build_read_url_tool(ctx: ToolContext) -> BaseTool:
    async def read(url: str) -> str:
        key = url.strip()
        cached = ctx.cached_call("read_url", key)
        if cached is not None:
            return cached
        if ctx.cap_reached("read_url", settings.read_url_max_reads):
            return (
                "The page read limit for this run is reached. Do not call read_url "
                "again. Answer from the pages you have, or say that you cannot find "
                "the answer."
            )

        ctx.use_call("read_url")
        text = await read_page(key)
        ctx.save_call("read_url", key, text)
        return text

    return StructuredTool.from_function(
        coroutine=read,
        name="read_url",
        description=(
            "Read the text of a web page at an http or https URL. Use it when the user gives a "
            "URL, or when a knowledge passage contains a link the user wants to open. It returns "
            "the page title and text. It does not follow links inside the page. "
            f"Read at most {settings.read_url_max_reads} pages per run; do not read the "
            "same URL twice."
        ),
        args_schema=ReadUrlArgs,
    )
