"""FastMCP entrypoint: builds the server, wires auth, routes, and tools.

Transport is **Streamable HTTP only** (``stateless_http=True``,
``json_response=True``) — this is a remote server, never stdio.

Built by Utsav Jain.
"""

from __future__ import annotations

import logging

from mcp.server.auth.settings import (
    AuthSettings,
    ClientRegistrationOptions,
    RevocationOptions,
)
from mcp.server.fastmcp import FastMCP
from pydantic import AnyHttpUrl

from app.auth.provider import MCP_SCOPE
from app.auth.routes import register_routes
from app.config import get_settings
from app.logging_config import configure_logging
from app.middleware import CorrelationIdMiddleware, OriginValidationMiddleware
from app.services import Services, build_services
from app.tools import register_tools

_log = logging.getLogger("app.server")

INSTRUCTIONS = (
    "Create and manage YouTube playlists: search for tracks, create playlists, "
    "add videos, and build playlists from seed songs. Searches are quota-heavy, "
    "so reuse results where possible. Built by Utsav Jain."
)


def build_server() -> FastMCP:
    settings = get_settings()
    configure_logging(settings.log_level)
    if not settings.oauth_configured:
        _log.warning("Google OAuth credentials are not set; auth will fail until configured.")
    services: Services = build_services()

    # NOTE: do NOT pass a `lifespan` that closes shared resources here. With
    # `stateless_http=True`, FastMCP attaches the constructor `lifespan` to the
    # low-level MCP server, which runs *once per request* — so a closing lifespan
    # would tear down the shared httpx client after the first call. The client
    # lives for the whole process and is released on shutdown.

    auth = AuthSettings(
        issuer_url=AnyHttpUrl(str(settings.server_url)),
        resource_server_url=AnyHttpUrl(str(settings.server_url)),
        required_scopes=[MCP_SCOPE],
        client_registration_options=ClientRegistrationOptions(
            enabled=True,
            valid_scopes=[MCP_SCOPE],
            default_scopes=[MCP_SCOPE],
        ),
        revocation_options=RevocationOptions(enabled=True),
    )

    mcp = FastMCP(
        name="youtube-music-mcp",
        instructions=INSTRUCTIONS,
        host=settings.host,
        port=settings.port,
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        auth=auth,
        auth_server_provider=services.provider,
    )

    register_routes(mcp, services)
    register_tools(mcp, services)
    return mcp


def main() -> None:
    import uvicorn

    server = build_server()
    settings = get_settings()
    app = server.streamable_http_app()
    # Origin check is added last so it runs first (outermost): reject cross-site
    # browser requests before any work, then tag the survivors with a request id.
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(OriginValidationMiddleware, allowed_origins=settings.allowed_origin_set)

    # log_config=None: keep our JSON root handler instead of uvicorn's text
    # formatters, so all logs render consistently (see app.logging_config).
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
