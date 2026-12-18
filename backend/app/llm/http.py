"""Shared HTTP transport policy for provider calls.

Every non-LangChain provider request (rerank, web search) goes through this
module, so timeout, proxy, retry and vendor call pacing live in one place.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings


class ProviderHttpError(RuntimeError):
    """A provider HTTP call failed. ``kind`` says where it failed."""

    def __init__(
        self,
        message: str,
        *,
        kind: str = "network",
        status_code: int | None = None,
        text: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.status_code = status_code
        self.text = text


@dataclass
class Pacer:
    """Serialize calls for one provider row and keep a minimum interval."""

    interval: float = 0.0
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_call_at: float = 0.0

    async def __aenter__(self) -> Pacer:
        await self._lock.acquire()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self._lock.release()

    async def wait(self) -> None:
        delay = self.next_call_at - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self.next_call_at = time.monotonic() + max(0.0, self.interval)

    def defer(self, delay: float) -> None:
        """Do not start the next call before this delay has passed."""
        wait = max(0.0, delay)
        self.next_call_at = max(self.next_call_at, time.monotonic() + wait)


_pacers: dict[str, Pacer] = {}


def pacer_for(key: str, interval: float = 0.0) -> Pacer:
    """Return the shared pacer of one provider row or vendor setting."""
    pacer = _pacers.get(key)
    if pacer is None:
        pacer = Pacer(interval=max(0.0, interval))
        _pacers[key] = pacer
    else:
        pacer.interval = max(0.0, interval)
    return pacer


@asynccontextmanager
async def provider_client(timeout: float) -> AsyncIterator[httpx.AsyncClient]:
    """One client for a provider call, with the configured proxy and timeout."""
    async with httpx.AsyncClient(
        timeout=timeout, proxy=settings.outbound_proxy or None
    ) as client:
        yield client


def _retry_delay(response: httpx.Response, attempt: int, base_delay: float) -> float:
    header = response.headers.get("retry-after", "").strip()
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    return max(2.0, base_delay) * (attempt + 1)


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json: Any = None,
    params: dict[str, Any] | None = None,
    attempts: int = 1,
    base_delay: float = 0.0,
    pacer: Pacer | None = None,
) -> Any:
    """Send one request and return its JSON body.

    Network errors, 429 and 5xx are retried up to ``attempts``. Other 4xx
    responses fail at once. Retry-After is honored. Typed errors tell the
    caller which stage failed.
    """
    total = max(1, attempts)
    for attempt in range(total):
        if pacer is not None:
            await pacer.wait()
        try:
            response = await client.request(
                method, url, headers=headers, json=json, params=params
            )
        except httpx.HTTPError as exc:
            if attempt + 1 < total:
                delay = max(2.0, base_delay) * (attempt + 1)
                if pacer is not None:
                    pacer.defer(delay)
                else:
                    await asyncio.sleep(delay)
                continue
            raise ProviderHttpError(
                f"the provider could not be reached: {exc}", kind="network"
            ) from exc

        retryable = response.status_code == 429 or response.status_code >= 500
        if retryable and attempt + 1 < total:
            delay = _retry_delay(response, attempt, base_delay)
            if pacer is not None:
                pacer.defer(delay)
            else:
                await asyncio.sleep(delay)
            continue
        if response.status_code >= 400:
            raise ProviderHttpError(
                f"returned {response.status_code}: {response.text[:200]}",
                kind="status",
                status_code=response.status_code,
                text=response.text,
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderHttpError(
                "returned invalid JSON", kind="json", text=response.text
            ) from exc
    raise ProviderHttpError("failed after retrying", kind="network")
