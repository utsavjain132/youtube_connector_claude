"""Tool registration. Handlers are thin: validate -> call youtube client -> shape.

Business logic lives in :mod:`app.youtube`, never here.
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from app.services import Services
from app.tools import about, build, playlists, search


def register_tools(mcp: FastMCP, services: Services) -> None:
    """Register every tool group on the given FastMCP server."""
    about.register(mcp, services)
    search.register(mcp, services)
    playlists.register(mcp, services)
    build.register(mcp, services)
