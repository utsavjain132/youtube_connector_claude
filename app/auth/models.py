"""Auth-side data models: stored Google credentials and pending transactions."""

from __future__ import annotations

from mcp.server.auth.provider import AuthorizationParams
from pydantic import BaseModel


class GoogleCredentials(BaseModel):
    """A user's downstream Google OAuth tokens, keyed by ``subject``.

    Never logged. ``subject`` is the stable Google account id ("sub" claim);
    ``email`` is kept only for display in the ``about``/diagnostics surface.
    """

    subject: str
    email: str | None = None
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
    callback route. Keyed by the ``state`` we hand to Google.
    """

    model_config = {"arbitrary_types_allowed": True}

    client_id: str
    params: AuthorizationParams
