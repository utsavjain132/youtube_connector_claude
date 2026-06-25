"""ASGI middleware concerns shared across the app."""

from __future__ import annotations

import logging
import secrets
from collections.abc import Iterable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logging_config import correlation_id

_log = logging.getLogger("app.middleware")


class CorrelationIdMiddleware:
    """Assign a short id to each HTTP request so its log lines group together.

    Honours an inbound ``X-Request-Id`` header when present (useful for tracing
    across hops), otherwise generates one. The id is exposed on every log line
    via the ``correlation_id`` contextvar and echoed back in the response.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        inbound = headers.get(b"x-request-id")
        cid = inbound.decode()[:64] if inbound else secrets.token_hex(4)
        token = correlation_id.set(cid)

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                raw = list(message.get("headers") or [])
                raw.append((b"x-request-id", cid.encode()))
                message["headers"] = raw
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            correlation_id.reset(token)


class OriginValidationMiddleware:
    """Reject browser requests carrying a disallowed ``Origin`` header.

    Guards against DNS-rebinding / cross-site abuse of this remote server (MCP
    spec security guidance; CLAUDE.md → Security). Non-browser MCP clients send
    no ``Origin`` and pass through untouched; browser clients must match the
    server's own origin or a configured allowlist.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str]) -> None:
        self.app = app
        self._allowed = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        origin = headers.get(b"origin")
        if origin is not None and origin.decode().lower() not in self._allowed:
            _log.warning("rejected request from disallowed origin")
            await self._forbidden(send)
            return

        await self.app(scope, receive, send)

    @staticmethod
    async def _forbidden(send: Send) -> None:
        body = b'{"error":"origin_not_allowed"}'
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
