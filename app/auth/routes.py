"""Custom HTTP routes for the Google OAuth callback.

Google redirects the user's browser here after consent. We resolve the pending
MCP authorization, mint an MCP authorization code, and bounce the browser back
to the MCP client's redirect URI.
"""

from __future__ import annotations

import logging

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse

from app.errors import YouTubeMCPError
from app.services import Services

_log = logging.getLogger("app.auth")

_ERROR_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>Connection failed</title></head>
<body style="font-family:system-ui;max-width:32rem;margin:4rem auto;text-align:center">
<h2>Couldn't connect your YouTube account</h2>
<p>{message}</p>
<p>You can close this window and try again from Claude.</p>
</body></html>"""


def register_routes(mcp: FastMCP, services: Services) -> None:
    @mcp.custom_route("/auth/google/callback", methods=["GET"])  # type: ignore[untyped-decorator]
    async def google_callback(request: Request) -> RedirectResponse | HTMLResponse:
        params = request.query_params
        error = params.get("error")
        if error:
            return HTMLResponse(
                _ERROR_PAGE.format(message=f"Google returned an error: {error}."),
                status_code=400,
            )

        code = params.get("code")
        state = params.get("state")
        if not code or not state:
            return HTMLResponse(
                _ERROR_PAGE.format(message="Missing authorization code or state."),
                status_code=400,
            )

        try:
            redirect_url = await services.provider.complete_authorization(state, code)
        except YouTubeMCPError as exc:
            return HTMLResponse(_ERROR_PAGE.format(message=str(exc)), status_code=400)
        except ValueError as exc:
            return HTMLResponse(_ERROR_PAGE.format(message=str(exc)), status_code=400)
        except Exception:
            _log.exception("unexpected error completing Google authorization")
            return HTMLResponse(
                _ERROR_PAGE.format(message="An unexpected error occurred."),
                status_code=500,
            )

        return RedirectResponse(url=redirect_url, status_code=302)

    @mcp.custom_route("/healthz", methods=["GET"])  # type: ignore[untyped-decorator]
    async def healthz(_request: Request) -> HTMLResponse:
        return HTMLResponse("ok")
