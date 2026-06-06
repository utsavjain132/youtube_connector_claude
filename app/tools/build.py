"""The ``find_and_build_playlist`` convenience tool (search + create + add).

This is the expensive one. It estimates quota cost up front and refuses to
start if today's remaining quota cannot cover it — rather than failing midway.
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from app.models import (
    MAX_BATCH_SIZE,
    BuildPlaylistResult,
    FailedItem,
    Privacy,
    QuotaEstimate,
    Track,
)
from app.services import Services
from app.tools._safe import safe_tool
from app.youtube.quota import estimate_build_cost


def register(mcp: FastMCP, services: Services) -> None:
    @mcp.tool(
        name="find_and_build_playlist",
        description=(
            "Convenience flow: search each seed song, create a new playlist, and "
            "add the best match for each. VERY quota-heavy (~100 units per seed "
            "plus 50 to create plus 50 per track). Estimates the cost first and "
            "refuses if today's quota can't cover it."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=False, idempotentHint=False
        ),
    )
    @safe_tool
    async def find_and_build_playlist(
        seed_songs: list[str],
        name: str,
        count: int = 10,
        privacy: Privacy = "private",
    ) -> BuildPlaylistResult:
        seeds = [s.strip() for s in seed_songs if s.strip()][:MAX_BATCH_SIZE]
        if not seeds:
            raise ValueError("seed_songs must contain at least one non-empty entry")
        if not name.strip():
            raise ValueError("name must not be empty")
        target = max(1, min(count, len(seeds), MAX_BATCH_SIZE))

        # --- Pre-flight estimate (report before executing) ---
        estimated = estimate_build_cost(len(seeds), target, create=True)
        remaining = services.quota.remaining()
        quota = QuotaEstimate(
            estimated_units=estimated,
            remaining_today=remaining,
            affordable=estimated <= remaining,
            note=(
                f"{len(seeds)} searches + 1 create + up to {target} adds."
                if estimated <= remaining
                else f"Need {estimated} units but only {remaining} remain today. "
                "Reduce the number of seed songs or wait for the quota to reset."
            ),
        )
        if not quota.affordable:
            return BuildPlaylistResult(quota=quota)

        yt = await services.youtube_for_current_user()

        # 1) Search each seed, take its best match (skip dupes across seeds).
        picked: list[Track] = []
        failed: list[FailedItem] = []
        chosen_ids: set[str] = set()
        for seed in seeds:
            if len(picked) >= target:
                break
            tracks = await yt.search_tracks(seed, 1)
            if not tracks:
                failed.append(FailedItem(id=seed, reason="no results"))
                continue
            track = tracks[0]
            if track.video_id in chosen_ids:
                continue
            chosen_ids.add(track.video_id)
            picked.append(track)

        if not picked:
            return BuildPlaylistResult(quota=quota, failed=failed)

        # 2) Create the playlist.
        playlist = await yt.create_playlist(name.strip(), "", privacy)

        # 3) Add each picked track (partial-failure tolerant).
        added: list[Track] = []
        for track in picked:
            try:
                await yt.add_video(playlist.playlist_id, track.video_id)
                added.append(track)
            except Exception as exc:
                failed.append(FailedItem(id=track.video_id, reason=str(exc)))
        playlist.item_count = len(added)

        return BuildPlaylistResult(playlist=playlist, added=added, failed=failed, quota=quota)
