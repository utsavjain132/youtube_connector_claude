"""Playlist tools: create, list, and add tracks (with de-duplication)."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from app.errors import NotFound
from app.models import (
    MAX_BATCH_SIZE,
    MAX_RESULTS_CAP,
    AddTracksResult,
    FailedItem,
    Playlist,
    PlaylistList,
    Privacy,
)
from app.services import Services
from app.tools._safe import safe_tool


def register(mcp: FastMCP, services: Services) -> None:
    @mcp.tool(
        name="list_my_playlists",
        description="List the authenticated user's YouTube playlists (title, id, "
        "item count, privacy). Cheap: 1 quota unit.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    @safe_tool
    async def list_my_playlists(max_results: int = 25) -> PlaylistList:
        n = max(1, min(max_results, MAX_RESULTS_CAP))
        yt = await services.youtube_for_current_user()
        return PlaylistList(playlists=await yt.list_my_playlists(n))

    @mcp.tool(
        name="create_playlist",
        description="Create a new, empty YouTube playlist. `privacy` is one of "
        "private | unlisted | public (default private). Costs 50 quota units.",
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=False, idempotentHint=False
        ),
    )
    @safe_tool
    async def create_playlist(
        title: str, description: str = "", privacy: Privacy = "private"
    ) -> Playlist:
        if not title.strip():
            raise ValueError("title must not be empty")
        yt = await services.youtube_for_current_user()
        return await yt.create_playlist(title.strip(), description, privacy)

    @mcp.tool(
        name="add_tracks_to_playlist",
        description=(
            "Append videos to a playlist by id. De-duplicates against videos "
            "already present and within the batch, so re-running is safe. Costs "
            "50 quota units per *new* video added. Returns which ids were added, "
            "skipped as duplicates, or failed."
        ),
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True),
    )
    @safe_tool
    async def add_tracks_to_playlist(playlist_id: str, video_ids: list[str]) -> AddTracksResult:
        if not playlist_id.strip():
            raise ValueError("playlist_id must not be empty")
        # Normalize: strip blanks, preserve order, drop in-batch duplicates.
        cleaned: list[str] = []
        seen_in_batch: set[str] = set()
        for vid in video_ids:
            v = vid.strip()
            if v and v not in seen_in_batch:
                seen_in_batch.add(v)
                cleaned.append(v)
        if not cleaned:
            raise ValueError("video_ids must contain at least one non-empty id")
        if len(cleaned) > MAX_BATCH_SIZE:
            raise ValueError(
                f"Too many videos in one batch ({len(cleaned)}); the limit is {MAX_BATCH_SIZE}."
            )

        yt = await services.youtube_for_current_user()
        # De-dupe against what's already in the playlist (cheap: 1 unit/page).
        try:
            existing = await yt.existing_video_ids(playlist_id)
        except NotFound:
            raise NotFound(f"Playlist '{playlist_id}' was not found.") from None

        result = AddTracksResult(playlist_id=playlist_id)
        for vid in cleaned:
            if vid in existing:
                result.skipped_duplicates.append(vid)
                continue
            try:
                await yt.add_video(playlist_id, vid)
                result.added.append(vid)
                existing.add(vid)
            except Exception as exc:  # per-item failure -> partial result
                result.failed.append(FailedItem(id=vid, reason=str(exc)))
        return result
