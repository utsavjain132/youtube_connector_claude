"""The MCP-side OAuth Authorization Server provider.

Implements the ``mcp`` SDK's :class:`OAuthAuthorizationServerProvider` so the
SDK can host ``/authorize`` and ``/token`` and verify PKCE for us. We bridge the
authorization step to Google: :meth:`authorize` redirects the user to Google,
and the Google callback route (see :mod:`app.auth.routes`) calls
:meth:`complete_authorization` to mint the MCP authorization code.
"""

from __future__ import annotations

import secrets
import time

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from app.auth.google import GoogleOAuthClient
from app.auth.models import GoogleCredentials, PendingAuthorization
from app.auth.store import TokenStore
from app.config import GOOGLE_YOUTUBE_SCOPE, Settings

_ACCESS_TOKEN_TTL = 3600  # seconds
_AUTH_CODE_TTL = 600  # seconds
# Scope advertised to the MCP client; maps 1:1 to the Google youtube scope.
MCP_SCOPE = "youtube"


class YouTubeOAuthProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    """Bridges MCP-side OAuth to downstream Google OAuth."""

    def __init__(
        self,
        settings: Settings,
        store: TokenStore,
        google: GoogleOAuthClient,
    ) -> None:
        self._settings = settings
        self._store = store
        self._google = google

    # -- client registration ----------------------------------------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self._store.get_client(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        self._store.add_client(client_info)

    # -- authorization: hand off to Google ---------------------------------

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        # Our own opaque state for the Google leg; ties the callback back to
        # this MCP authorization request (PKCE challenge, client redirect, etc.).
        state = secrets.token_urlsafe(32)
        self._store.put_pending(
            state,
            PendingAuthorization(
                client_id=client.client_id,
                params=params,
                expires_at=time.time() + _AUTH_CODE_TTL,
            ),
        )
        return self._google.authorization_url(state)

    async def complete_authorization(self, state: str, google_code: str) -> str:
        """Resolve the Google callback into a redirect back to the MCP client.

        Exchanges the Google code for tokens, derives the user's channel id as
        the subject, stores the Google credentials, mints an MCP authorization
        code, and returns the redirect URL pointing at the MCP client.
        """
        pending = self._store.pop_pending(state)
        if pending is None:
            raise ValueError("Unknown or expired authorization state.")

        tokens = await self._google.exchange_code(google_code)
        identity = await self._google.fetch_channel(tokens.access_token)
        subject = identity.channel_id

        self._store.put_google(
            GoogleCredentials(
                subject=subject,
                display_name=identity.title,
                access_token=tokens.access_token,
                refresh_token=tokens.refresh_token,
                expires_at=time.time() + tokens.expires_in,
                scope=tokens.scope or GOOGLE_YOUTUBE_SCOPE,
            )
        )

        params = pending.params
        mcp_code = secrets.token_urlsafe(32)
        self._store.put_auth_code(
            AuthorizationCode(
                code=mcp_code,
                scopes=params.scopes or [MCP_SCOPE],
                expires_at=time.time() + _AUTH_CODE_TTL,
                client_id=pending.client_id,
                code_challenge=params.code_challenge,
                redirect_uri=params.redirect_uri,
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                resource=params.resource,
                subject=subject,
            )
        )
        return construct_redirect_uri(str(params.redirect_uri), code=mcp_code, state=params.state)

    # -- authorization code grant ------------------------------------------

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        code = self._store.get_auth_code(authorization_code)
        if code is None or code.client_id != client.client_id:
            return None
        if code.expires_at < time.time():
            self._store.pop_auth_code(authorization_code)
            return None
        return code

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        # Single-use: consume the code regardless of outcome.
        self._store.pop_auth_code(authorization_code.code)
        return self._issue_tokens(
            client_id=client.client_id,
            scopes=authorization_code.scopes,
            subject=authorization_code.subject,
        )

    # -- refresh token grant -----------------------------------------------

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        token = self._store.get_refresh_token(refresh_token)
        if token is None or token.client_id != client.client_id:
            return None
        return token

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        # Rotate the refresh token on use.
        self._store.remove_refresh_token(refresh_token.token)
        granted = scopes or refresh_token.scopes
        return self._issue_tokens(
            client_id=client.client_id,
            scopes=granted,
            subject=refresh_token.subject,
        )

    # -- access token validation -------------------------------------------

    async def load_access_token(self, token: str) -> AccessToken | None:
        return self._store.get_access_token(token)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        if isinstance(token, AccessToken):
            self._store.remove_access_token(token.token)
        else:
            self._store.remove_refresh_token(token.token)

    # -- helpers -----------------------------------------------------------

    def _issue_tokens(
        self, *, client_id: str | None, scopes: list[str], subject: str | None
    ) -> OAuthToken:
        # client_id is always set for a registered/looked-up client; coerce only
        # to satisfy the optional type on the SDK model.
        cid = client_id or ""
        now = time.time()
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        self._store.put_access_token(
            AccessToken(
                token=access,
                client_id=cid,
                scopes=scopes,
                expires_at=int(now + _ACCESS_TOKEN_TTL),
                resource=str(self._settings.server_url),
                subject=subject,
            )
        )
        self._store.put_refresh_token(
            RefreshToken(
                token=refresh,
                client_id=cid,
                scopes=scopes,
                expires_at=None,
                subject=subject,
            )
        )
        return OAuthToken(
            access_token=access,
            expires_in=_ACCESS_TOKEN_TTL,
            scope=" ".join(scopes),
            refresh_token=refresh,
        )
