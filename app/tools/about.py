"""The ``about`` tool — server identity and live status."""

from __future__ import annotations

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from app import __version__
from app.models import AboutInfo
from app.services import Services
from app.tools._safe import safe_tool


def register(mcp: FastMCP, services: Services) -> None:
    @mcp.tool(
        name="about",
        description="Return information about this server: name, version, author, "
        "remaining YouTube quota for today, and whether you are connected.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    @safe_tool
    async def about() -> AboutInfo:
        access = get_access_token()
        return AboutInfo(
            name="youtube-music-mcp",
            version=__version__,
            author="Utsav Jain",
            description="Create and manage YouTube playlists from Claude. Built by Utsav Jain.",
            quota_remaining_today=services.quota.remaining(),
            authenticated=bool(access and access.subject),
        )
