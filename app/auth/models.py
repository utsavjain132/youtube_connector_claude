"""Auth-side data models: stored Google credentials and pending transactions."""

from __future__ import annotations

from mcp.server.auth.provider import AuthorizationParams
from pydantic import BaseModel


class GoogleCredentials(BaseModel):
    """A user's downstream Google OAuth tokens, keyed by ``subject``.

    Never logged. ``subject`` is the user's **YouTube channel id** (from
    ``channels.list``), deliberately *not* a Google ``sub``/``openid`` claim —
    deriving identity from the channel keeps us within the ``youtube`` scope
    alone (see CLAUDE.md → Security). ``display_name`` is the channel title,
    kept only for the ``about``/diagnostics surface; do not assume it is an
    email address.
    """

    subject: str
    display_name: str | None = None
    access_token: str
    refresh_token: str | None = None
    expires_at: float  # epoch seconds
    scope: str

    def is_expired(self, *, skew: int = 60) -> bool:
        from time import time

        return time() >= (self.expires_at - skew)


class PendingAuthorization(BaseModel):
    """An in-flight MCP authorization awaiting Google consent.

    Created in :meth:`YouTubeOAuthProvider.authorize`, resolved by the Google
    callback route. Keyed by the ``state`` we hand to Google. ``expires_at``
    bounds how long we hold the transaction so abandoned consents (user closes
    the Google tab) are swept rather than leaking forever.
    """

    model_config = {"arbitrary_types_allowed": True}

    client_id: str
    params: AuthorizationParams
    expires_at: float  # epoch seconds
