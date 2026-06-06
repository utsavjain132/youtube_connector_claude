"""Downstream Google OAuth 2.0 client (we are the OAuth *client* here).

We request **only** the ``youtube`` scope. To identify the user without
broadening scope (no ``openid``/``email``), we derive a stable ``subject`` from
their YouTube channel id via ``channels.list`` — which the youtube scope already
permits.
"""

from __future__ import annotations

from urllib.parse import urlencode

import httpx
from pydantic import BaseModel

from app.config import GOOGLE_YOUTUBE_SCOPE, Settings
from app.errors import AuthExpired, UpstreamError

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
YOUTUBE_CHANNELS_ENDPOINT = "https://www.googleapis.com/youtube/v3/channels"


class GoogleTokens(BaseModel):
    """Raw token material returned by Google's token endpoint."""

    access_token: str
    refresh_token: str | None = None
    expires_in: int = 3600
    scope: str = GOOGLE_YOUTUBE_SCOPE


class ChannelIdentity(BaseModel):
    """The user's primary YouTube channel, used as the stable subject."""

    channel_id: str
    title: str | None = None


class GoogleOAuthClient:
    """Thin async wrapper over Google's OAuth + the channels.list lookup."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._s = settings
        self._http = http

    def authorization_url(self, state: str) -> str:
        """Build the Google consent URL the user is redirected to.

        ``access_type=offline`` + ``prompt=consent`` ensures we receive a
        refresh token so the connection survives access-token expiry.
        """
        query = urlencode(
            {
                "client_id": self._s.google_client_id,
                "redirect_uri": self._s.google_redirect_uri,
                "response_type": "code",
                "scope": GOOGLE_YOUTUBE_SCOPE,
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
                "state": state,
            }
        )
        return f"{GOOGLE_AUTH_ENDPOINT}?{query}"

    async def exchange_code(self, code: str) -> GoogleTokens:
        """Exchange a Google authorization code for tokens."""
        resp = await self._http.post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": self._s.google_client_id,
                "client_secret": self._s.google_client_secret,
                "redirect_uri": self._s.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if resp.status_code >= 400:
            raise UpstreamError("Google rejected the authorization code exchange.")
        return GoogleTokens.model_validate(resp.json())

    async def refresh_access_token(self, refresh_token: str) -> GoogleTokens:
        """Mint a fresh Google access token from a stored refresh token."""
        resp = await self._http.post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "refresh_token": refresh_token,
                "client_id": self._s.google_client_id,
                "client_secret": self._s.google_client_secret,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code >= 400:
            raise AuthExpired("Google refused to refresh the token; re-authentication required.")
        tokens = GoogleTokens.model_validate(resp.json())
        # Refresh responses omit the refresh token; preserve the original.
        if not tokens.refresh_token:
            tokens.refresh_token = refresh_token
        return tokens

    async def fetch_channel(self, access_token: str) -> ChannelIdentity:
        """Look up the user's primary channel id (the stable subject)."""
        resp = await self._http.get(
            YOUTUBE_CHANNELS_ENDPOINT,
            params={"part": "snippet", "mine": "true"},
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code == 401:
            raise AuthExpired("Google access token was not accepted.")
        if resp.status_code >= 400:
            raise UpstreamError("Could not read your YouTube channel from Google.")
        items = resp.json().get("items", [])
        if not items:
            raise UpstreamError(
                "No YouTube channel is associated with this Google account. "
                "Create a channel at youtube.com and reconnect."
            )
        item = items[0]
        return ChannelIdentity(
            channel_id=item["id"],
            title=item.get("snippet", {}).get("title"),
        )
