"""End-to-end tests of the OAuth provider's bridge to Google (Google stubbed)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from mcp.server.auth.provider import AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyHttpUrl, AnyUrl

from app.auth.google import ChannelIdentity, GoogleTokens
from app.auth.provider import YouTubeOAuthProvider
from app.auth.store import TokenStore
from app.config import Settings


class FakeGoogle:
    """Stand-in for GoogleOAuthClient with no network."""

    def __init__(self) -> None:
        self.exchanged: list[str] = []

    def authorization_url(self, state: str) -> str:
        return f"https://accounts.google.com/o/oauth2/v2/auth?state={state}"

    async def exchange_code(self, code: str) -> GoogleTokens:
        self.exchanged.append(code)
        return GoogleTokens(access_token="g-access", refresh_token="g-refresh", expires_in=3600)

    async def refresh_access_token(self, refresh_token: str) -> GoogleTokens:
        return GoogleTokens(access_token="g-access-2", refresh_token=refresh_token)

    async def fetch_channel(self, access_token: str) -> ChannelIdentity:
        return ChannelIdentity(channel_id="UC_chan_42", title="My Channel")


@pytest.fixture
def setup() -> tuple[YouTubeOAuthProvider, TokenStore, FakeGoogle, OAuthClientInformationFull]:
    settings = Settings(server_url=AnyHttpUrl("http://localhost:8000"))
    store = TokenStore()
    google = FakeGoogle()
    provider = YouTubeOAuthProvider(settings, store, google)  # type: ignore[arg-type]
    client = OAuthClientInformationFull(
        client_id="mcp-client-1",
        redirect_uris=[AnyUrl("https://claude.ai/callback")],
        token_endpoint_auth_method="none",
    )
    return provider, store, google, client


def _params() -> AuthorizationParams:
    return AuthorizationParams(
        state="client-state",
        scopes=["youtube"],
        code_challenge="challenge123",
        redirect_uri=AnyUrl("https://claude.ai/callback"),
        redirect_uri_provided_explicitly=True,
        resource="http://localhost:8000",
    )


async def test_full_authorization_code_flow(
    setup: tuple[YouTubeOAuthProvider, TokenStore, FakeGoogle, OAuthClientInformationFull],
) -> None:
    provider, store, google, client = setup
    await provider.register_client(client)
    assert await provider.get_client("mcp-client-1") is client

    # 1) authorize -> redirect to Google carrying our state
    google_url = await provider.authorize(client, _params())
    state = parse_qs(urlparse(google_url).query)["state"][0]

    # 2) Google calls back -> we mint an MCP code and redirect to the client
    redirect = await provider.complete_authorization(state, "google-code")
    qs = parse_qs(urlparse(redirect).query)
    assert qs["state"][0] == "client-state"  # original client state preserved
    mcp_code = qs["code"][0]
    assert google.exchanged == ["google-code"]

    # Google creds stored under the channel id (our subject)
    creds = store.get_google("UC_chan_42")
    assert creds is not None and creds.access_token == "g-access"

    # 3) client exchanges the MCP code (SDK already verified PKCE) for tokens
    auth_code = await provider.load_authorization_code(client, mcp_code)
    assert auth_code is not None
    assert auth_code.code_challenge == "challenge123"
    token = await provider.exchange_authorization_code(client, auth_code)
    assert token.refresh_token

    # 4) the issued access token resolves back to the same subject
    access = await provider.load_access_token(token.access_token)
    assert access is not None and access.subject == "UC_chan_42"

    # auth code is single-use
    assert await provider.load_authorization_code(client, mcp_code) is None


async def test_refresh_token_rotation(
    setup: tuple[YouTubeOAuthProvider, TokenStore, FakeGoogle, OAuthClientInformationFull],
) -> None:
    provider, _store, _google, client = setup
    await provider.register_client(client)
    google_url = await provider.authorize(client, _params())
    state = parse_qs(urlparse(google_url).query)["state"][0]
    redirect = await provider.complete_authorization(state, "google-code")
    mcp_code = parse_qs(urlparse(redirect).query)["code"][0]
    auth_code = await provider.load_authorization_code(client, mcp_code)
    assert auth_code is not None
    token = await provider.exchange_authorization_code(client, auth_code)

    old_refresh = token.refresh_token
    assert old_refresh is not None
    rt = await provider.load_refresh_token(client, old_refresh)
    assert rt is not None
    new_token = await provider.exchange_refresh_token(client, rt, ["youtube"])
    # old refresh token is rotated out
    assert await provider.load_refresh_token(client, old_refresh) is None
    assert new_token.access_token != token.access_token
