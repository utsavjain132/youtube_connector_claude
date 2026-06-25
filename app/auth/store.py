"""In-memory storage for OAuth state and per-user Google credentials.

v0.1 keeps everything in process memory. This is correct for a single Railway
instance; a restart forces users to re-authenticate, and it does not span
multiple replicas. The seams here (one class, simple methods) are intentionally
easy to back with Redis/Postgres later without touching the provider.

Nothing in here is ever logged.
"""

from __future__ import annotations

import threading
import time

from mcp.server.auth.provider import AccessToken, AuthorizationCode, RefreshToken
from mcp.shared.auth import OAuthClientInformationFull

from app.auth.models import GoogleCredentials, PendingAuthorization


class TokenStore:
    """Thread-safe store for clients, codes, tokens, and Google credentials."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: dict[str, OAuthClientInformationFull] = {}
        self._pending: dict[str, PendingAuthorization] = {}
        self._auth_codes: dict[str, AuthorizationCode] = {}
        self._access_tokens: dict[str, AccessToken] = {}
        self._refresh_tokens: dict[str, RefreshToken] = {}
        self._google: dict[str, GoogleCredentials] = {}

    # -- registered MCP clients (Dynamic Client Registration) --------------

    def add_client(self, client: OAuthClientInformationFull) -> None:
        if client.client_id is None:
            return
        with self._lock:
            self._clients[client.client_id] = client

    def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        with self._lock:
            return self._clients.get(client_id)

    # -- pending authorizations (keyed by the state sent to Google) --------

    def put_pending(self, state: str, pending: PendingAuthorization) -> None:
        with self._lock:
            self._sweep_expired_locked()
            self._pending[state] = pending

    def pop_pending(self, state: str) -> PendingAuthorization | None:
        with self._lock:
            pending = self._pending.pop(state, None)
        # A consent the user took too long to complete is treated as absent.
        if pending is not None and pending.expires_at < time.time():
            return None
        return pending

    def _sweep_expired_locked(self) -> None:
        """Drop expired pending authorizations and auth codes.

        Called opportunistically under the lock whenever new short-lived state
        is stored, so abandoned transactions cannot accumulate without bound in
        this in-memory store. Cheap: both maps are small in practice.
        """
        now = time.time()
        for state, pending in list(self._pending.items()):
            if pending.expires_at < now:
                del self._pending[state]
        for code, auth in list(self._auth_codes.items()):
            if auth.expires_at < now:
                del self._auth_codes[code]

    # -- MCP authorization codes -------------------------------------------

    def put_auth_code(self, code: AuthorizationCode) -> None:
        with self._lock:
            self._sweep_expired_locked()
            self._auth_codes[code.code] = code

    def get_auth_code(self, code: str) -> AuthorizationCode | None:
        with self._lock:
            return self._auth_codes.get(code)

    def pop_auth_code(self, code: str) -> AuthorizationCode | None:
        with self._lock:
            return self._auth_codes.pop(code, None)

    # -- MCP access / refresh tokens ---------------------------------------

    def put_access_token(self, token: AccessToken) -> None:
        with self._lock:
            self._access_tokens[token.token] = token

    def get_access_token(self, token: str) -> AccessToken | None:
        with self._lock:
            at = self._access_tokens.get(token)
        if at and at.expires_at and time.time() >= at.expires_at:
            self.remove_access_token(token)
            return None
        return at

    def remove_access_token(self, token: str) -> None:
        with self._lock:
            self._access_tokens.pop(token, None)

    def put_refresh_token(self, token: RefreshToken) -> None:
        with self._lock:
            self._refresh_tokens[token.token] = token

    def get_refresh_token(self, token: str) -> RefreshToken | None:
        with self._lock:
            return self._refresh_tokens.get(token)

    def remove_refresh_token(self, token: str) -> None:
        with self._lock:
            self._refresh_tokens.pop(token, None)

    # -- downstream Google credentials, keyed by subject -------------------

    def put_google(self, creds: GoogleCredentials) -> None:
        with self._lock:
            self._google[creds.subject] = creds

    def get_google(self, subject: str) -> GoogleCredentials | None:
        with self._lock:
            return self._google.get(subject)
