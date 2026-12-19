"""CORS for the public API only.

Browser widget calls come from another origin. A preflight request carries no
API key, so it gets the protocol headers without access to data. The real
request checks the key and its origin rules, then marks the response as allowed.
"""

from __future__ import annotations

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

ALLOW_HEADERS = "Authorization, Content-Type, X-API-Key"
EXPOSE_HEADERS = "Retry-After, X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Reset"


async def _empty(send: Send, status: int, headers: list[tuple[bytes, bytes]]) -> None:
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": b""})


class PublicCorsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/public/"):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if scope["method"] == "OPTIONS":
            if not origin:
                await _empty(send, 204, [])
                return
            await _empty(
                send,
                204,
                [
                    (b"access-control-allow-origin", origin.encode("latin-1")),
                    (b"access-control-allow-methods", b"GET, POST, PATCH, OPTIONS"),
                    (b"access-control-allow-headers", ALLOW_HEADERS.encode("latin-1")),
                    (b"access-control-max-age", b"600"),
                    (b"vary", b"Origin"),
                ],
            )
            return

        if not origin:
            await self.app(scope, receive, send)
            return

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                state = scope.get("state") or {}
                if state.get("public_cors_origin"):
                    raw = list(message.get("headers", []))
                    raw.append((b"access-control-allow-origin", origin.encode("latin-1")))
                    raw.append((b"vary", b"Origin"))
                    raw.append((b"access-control-expose-headers", EXPOSE_HEADERS.encode("latin-1")))
                    message["headers"] = raw
            await send(message)

        await self.app(scope, receive, send_with_cors)
