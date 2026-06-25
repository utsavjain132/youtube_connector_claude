"""Process-wide service container and per-request user resolution.

Holds the shared, long-lived objects (settings, token store, quota tracker, a
pooled ``httpx.AsyncClient``, the Google client, and the OAuth provider) and
knows how to turn the current request's MCP access token into an authenticated
:class:`YouTubeClient` for that specific user.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx
from mcp.server.auth.middleware.auth_context import get_access_token

from app.auth.google import GoogleOAuthClient
from app.auth.provider import YouTubeOAuthProvider
from app.auth.store import TokenStore
from app.config import Settings, get_settings
from app.errors import AuthExpired, RateLimited
from app.rate_limit import RateLimiter
from app.youtube.cache import SearchCache
from app.youtube.client import YouTubeClient
from app.youtube.quota import QuotaTracker


@dataclass
class Services:
    """Container for shared, long-lived dependencies."""

    settings: Settings
    store: TokenStore
    quota: QuotaTracker
    cache: SearchCache
    rate_limiter: RateLimiter
    http: httpx.AsyncClient
    google: GoogleOAuthClient
    provider: YouTubeOAuthProvider

    async def aclose(self) -> None:
        await self.http.aclose()

    async def youtube_for_current_user(self) -> YouTubeClient:
        """Resolve the caller into an authenticated YouTube client.

        Reads the validated MCP access token from request context, looks up the
        user's stored Google credentials, refreshes the Google access token if
        it has expired, and returns a client bound to that token.
        """
        access = get_access_token()
        if access is None or not access.subject:
            raise AuthExpired("Not authenticated. Connect your YouTube account first.")

        if not self.rate_limiter.allow(access.subject):
            raise RateLimited(
                "You're sending requests too quickly. Please wait a moment and try again."
            )

        creds = self.store.get_google(access.subject)
        if creds is None:
            raise AuthExpired("No YouTube credentials on file. Please reconnect your account.")

        if creds.is_expired():
            if not creds.refresh_token:
                raise AuthExpired("Your YouTube session expired. Please reconnect your account.")
            tokens = await self.google.refresh_access_token(creds.refresh_token)
            creds.access_token = tokens.access_token
            creds.refresh_token = tokens.refresh_token or creds.refresh_token
            creds.expires_at = time.time() + tokens.expires_in
            self.store.put_google(creds)

        return YouTubeClient(creds.access_token, self.quota, http=self.http, cache=self.cache)


def build_services() -> Services:
    """Construct the service container from environment settings."""
    settings = get_settings()
    store = TokenStore()
    quota = QuotaTracker(settings.youtube_quota_daily, floor=settings.youtube_quota_floor)
    cache = SearchCache(
        settings.search_cache_ttl_seconds,
        settings.search_cache_max_entries,
    )
    rate_limiter = RateLimiter(settings.rate_limit_per_minute)
    http = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
    google = GoogleOAuthClient(settings, http)
    provider = YouTubeOAuthProvider(settings, store, google)
    return Services(
        settings=settings,
        store=store,
        quota=quota,
        cache=cache,
        rate_limiter=rate_limiter,
        http=http,
        google=google,
        provider=provider,
    )
