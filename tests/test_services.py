"""Tests for per-request user resolution: refresh, rate limit, auth guard."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

import pytest
from mcp.server.auth.middleware.auth_context import AuthenticatedUser, auth_context_var
from mcp.server.auth.provider import AccessToken

from app.auth.google import GoogleTokens
from app.auth.models import GoogleCredentials
from app.config import GOOGLE_YOUTUBE_SCOPE
from app.errors import AuthExpired, RateLimited
from app.rate_limit import RateLimiter
from app.services import Services, build_services


class FakeGoogle:
    def __init__(self) -> None:
        self.refreshed: list[str] = []

    async def refresh_access_token(self, refresh_token: str) -> GoogleTokens:
        self.refreshed.append(refresh_token)
        return GoogleTokens(
            access_token="fresh-access", refresh_token=refresh_token, expires_in=3600
        )


@pytest.fixture
async def services() -> AsyncIterator[Services]:
    svc = build_services()
    svc.google = FakeGoogle()  # type: ignore[assignment]
    try:
        yield svc
    finally:
        await svc.aclose()


@contextmanager
def _authenticated_as(subject: str) -> Iterator[None]:
    token = AccessToken(token="mcp-tok", client_id="c", scopes=["youtube"], subject=subject)
    reset = auth_context_var.set(AuthenticatedUser(token))
    try:
        yield
    finally:
        auth_context_var.reset(reset)


def _store_creds(svc: Services, subject: str, *, expires_in: float, refresh: str | None) -> None:
    svc.store.put_google(
        GoogleCredentials(
            subject=subject,
            access_token="stale",
            refresh_token=refresh,
            expires_at=time.time() + expires_in,
            scope=GOOGLE_YOUTUBE_SCOPE,
        )
    )


async def test_unauthenticated_raises(services: Services) -> None:
    with pytest.raises(AuthExpired):
        await services.youtube_for_current_user()


async def test_refreshes_expired_google_token(services: Services) -> None:
    subject = "UC_refresh"
    _store_creds(services, subject, expires_in=-10, refresh="r1")  # already expired
    with _authenticated_as(subject):
        await services.youtube_for_current_user()
    creds = services.store.get_google(subject)
    assert creds is not None and creds.access_token == "fresh-access"
    assert services.google.refreshed == ["r1"]  # type: ignore[attr-defined]


async def test_expired_without_refresh_token_requires_reauth(services: Services) -> None:
    subject = "UC_noref"
    _store_creds(services, subject, expires_in=-10, refresh=None)
    with _authenticated_as(subject), pytest.raises(AuthExpired):
        await services.youtube_for_current_user()


async def test_rate_limit_blocks_excess(services: Services) -> None:
    services.rate_limiter = RateLimiter(per_minute=1, now=lambda: 0.0)
    subject = "UC_rl"
    _store_creds(services, subject, expires_in=3600, refresh="r")
    with _authenticated_as(subject):
        await services.youtube_for_current_user()  # first consumes the only token
        with pytest.raises(RateLimited):
            await services.youtube_for_current_user()
