"""Tests for the Origin-validation ASGI middleware."""

from __future__ import annotations

from typing import Any

from app.middleware import OriginValidationMiddleware

ALLOWED = frozenset({"https://app.example.com"})


async def _ok_app(scope: Any, receive: Any, send: Any) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def _scope(origin: bytes | None) -> dict[str, Any]:
    headers = [(b"origin", origin)] if origin is not None else []
    return {"type": "http", "headers": headers}


async def _run(mw: OriginValidationMiddleware, scope: dict[str, Any]) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b""}

    await mw(scope, receive, send)
    return sent


async def test_allows_request_with_no_origin() -> None:
    mw = OriginValidationMiddleware(_ok_app, ALLOWED)
    sent = await _run(mw, _scope(None))
    assert sent[0]["status"] == 200


async def test_allows_matching_origin() -> None:
    mw = OriginValidationMiddleware(_ok_app, ALLOWED)
    sent = await _run(mw, _scope(b"https://app.example.com"))
    assert sent[0]["status"] == 200


async def test_rejects_disallowed_origin() -> None:
    mw = OriginValidationMiddleware(_ok_app, ALLOWED)
    sent = await _run(mw, _scope(b"https://evil.example.com"))
    assert sent[0]["status"] == 403


async def test_non_http_scope_passes_through() -> None:
    seen: list[str] = []

    async def lifespan_app(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["type"])

    mw = OriginValidationMiddleware(lifespan_app, ALLOWED)
    await mw({"type": "lifespan"}, None, None)  # type: ignore[arg-type]
    assert seen == ["lifespan"]
