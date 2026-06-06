"""Tool-level test of the add_tracks de-dupe + partial-failure contract."""

from __future__ import annotations

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from app.models import AddTracksResult
from app.services import build_services
from app.tools import register_tools


class FakeYouTube:
    """Minimal stand-in for YouTubeClient used by the playlist tools."""

    def __init__(self, existing: set[str], fail_on: set[str] | None = None) -> None:
        self._existing = existing
        self._fail_on = fail_on or set()
        self.added: list[str] = []

    async def existing_video_ids(self, playlist_id: str) -> set[str]:
        return set(self._existing)

    async def add_video(self, playlist_id: str, video_id: str) -> None:
        if video_id in self._fail_on:
            raise RuntimeError("upstream rejected video")
        self.added.append(video_id)


@pytest.fixture
def mcp_with_fake(monkeypatch: pytest.MonkeyPatch) -> tuple[FastMCP, FakeYouTube]:
    services = build_services()
    fake = FakeYouTube(existing={"already_there"}, fail_on={"bad_id"})

    async def _fake_yt() -> FakeYouTube:
        return fake

    monkeypatch.setattr(services, "youtube_for_current_user", _fake_yt)
    mcp = FastMCP(name="test")
    register_tools(mcp, services)
    return mcp, fake


async def test_add_tracks_dedupes_and_reports_partial_failure(
    mcp_with_fake: tuple[FastMCP, FakeYouTube],
) -> None:
    mcp, fake = mcp_with_fake
    result = await mcp._tool_manager.call_tool(
        "add_tracks_to_playlist",
        {
            "playlist_id": "PL1",
            # already_there: existing; dup_new appears twice; bad_id fails.
            "video_ids": ["new1", "already_there", "dup_new", "dup_new", "bad_id"],
        },
        context=None,
        convert_result=False,
    )
    assert isinstance(result, AddTracksResult)
    assert result.added == ["new1", "dup_new"]
    assert result.skipped_duplicates == ["already_there"]
    assert [f.id for f in result.failed] == ["bad_id"]
    # Only genuinely new, non-duplicate ids were sent upstream.
    assert fake.added == ["new1", "dup_new"]


async def test_add_tracks_rejects_empty_batch(
    mcp_with_fake: tuple[FastMCP, FakeYouTube],
) -> None:
    mcp, _ = mcp_with_fake
    with pytest.raises(ToolError):  # safe_tool wraps the validation message
        await mcp._tool_manager.call_tool(
            "add_tracks_to_playlist",
            {"playlist_id": "PL1", "video_ids": ["   ", ""]},
            context=None,
            convert_result=False,
        )
