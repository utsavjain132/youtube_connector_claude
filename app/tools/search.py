"""The ``search_tracks`` tool."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from app.models import MAX_RESULTS_CAP, SearchResult
from app.services import Services
from app.tools._safe import safe_tool


def register(mcp: FastMCP, services: Services) -> None:
    @mcp.tool(
        name="search_tracks",
        description=(
            "Search YouTube for videos matching a song or artist. Returns up to "
            "`max_results` tracks (video id, title, channel, URL). Costs 100 units "
            "of daily quota per call, so prefer one focused query over many."
        ),
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
    )
    @safe_tool
    async def search_tracks(query: str, max_results: int = 5) -> SearchResult:
        if not query.strip():
            raise ValueError("query must not be empty")
        n = max(1, min(max_results, MAX_RESULTS_CAP))
        yt = await services.youtube_for_current_user()
        tracks = await yt.search_tracks(query, n)
        return SearchResult(query=query, tracks=tracks)
