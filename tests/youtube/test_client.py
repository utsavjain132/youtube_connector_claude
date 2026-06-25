"""Contract tests for the YouTube client using mocked HTTP (respx)."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.errors import AuthExpired, NotFound, QuotaExceeded
from app.youtube.cache import SearchCache
from app.youtube.client import API_BASE, YouTubeClient
from app.youtube.quota import QuotaTracker


def _client(quota: QuotaTracker | None = None) -> YouTubeClient:
    q = quota or QuotaTracker(daily_limit=10_000)
    return YouTubeClient("fake-token", q, http=httpx.AsyncClient())


@respx.mock
async def test_search_tracks_parses_and_charges() -> None:
    respx.get(f"{API_BASE}/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": {"videoId": "abc123"},
                        "snippet": {
                            "title": "Song A",
                            "channelTitle": "Artist",
                            "thumbnails": {"default": {"url": "http://img"}},
                        },
                    }
                ]
            },
        )
    )
    q = QuotaTracker(daily_limit=10_000)
    yt = _client(q)
    tracks = await yt.search_tracks("hello", 5)
    assert len(tracks) == 1
    assert tracks[0].video_id == "abc123"
    assert tracks[0].url == "https://www.youtube.com/watch?v=abc123"
    assert q.used_today == 100  # search.list costs 100


@respx.mock
async def test_search_cache_makes_repeat_query_free() -> None:
    route = respx.get(f"{API_BASE}/search").mock(
        return_value=httpx.Response(
            200,
            json={"items": [{"id": {"videoId": "v"}, "snippet": {"title": "t"}}]},
        )
    )
    q = QuotaTracker(daily_limit=10_000)
    cache = SearchCache(ttl_seconds=100, max_entries=8)
    yt = YouTubeClient("fake-token", q, http=httpx.AsyncClient(), cache=cache)
    first = await yt.search_tracks("hello", 5)
    second = await yt.search_tracks("hello", 5)  # identical -> cache hit
    assert [t.video_id for t in first] == [t.video_id for t in second] == ["v"]
    assert route.call_count == 1  # network hit only once
    assert q.used_today == 100  # charged once, not twice


@respx.mock
async def test_failed_search_refunds_quota() -> None:
    respx.get(f"{API_BASE}/search").mock(
        return_value=httpx.Response(404, json={"error": {"message": "nope"}})
    )
    q = QuotaTracker(daily_limit=10_000)
    yt = _client(q)
    with pytest.raises(NotFound):
        await yt.search_tracks("hello", 5)
    assert q.used_today == 0  # 100 charged, then refunded when the call failed


@respx.mock
async def test_quota_charged_before_call_and_blocks() -> None:
    q = QuotaTracker(daily_limit=50)  # cannot afford a 100-unit search
    route = respx.get(f"{API_BASE}/search").mock(return_value=httpx.Response(200, json={}))
    yt = _client(q)
    with pytest.raises(QuotaExceeded):
        await yt.search_tracks("hello", 5)
    assert not route.called  # refused before hitting the network


@respx.mock
async def test_401_maps_to_auth_expired() -> None:
    respx.get(f"{API_BASE}/playlists").mock(
        return_value=httpx.Response(401, json={"error": {"message": "bad creds"}})
    )
    yt = _client()
    with pytest.raises(AuthExpired):
        await yt.list_my_playlists(25)


@respx.mock
async def test_403_quota_maps_to_quota_exceeded() -> None:
    respx.get(f"{API_BASE}/playlists").mock(
        return_value=httpx.Response(
            403,
            json={"error": {"errors": [{"reason": "quotaExceeded"}], "message": "quota"}},
        )
    )
    yt = _client()
    with pytest.raises(QuotaExceeded):
        await yt.list_my_playlists(25)


@respx.mock
async def test_404_maps_to_not_found() -> None:
    respx.get(f"{API_BASE}/playlistItems").mock(
        return_value=httpx.Response(404, json={"error": {"message": "no playlist"}})
    )
    yt = _client()
    with pytest.raises(NotFound):
        await yt.existing_video_ids("missing")


@respx.mock
async def test_existing_video_ids_paginates() -> None:
    route = respx.get(f"{API_BASE}/playlistItems")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "items": [{"contentDetails": {"videoId": "v1"}}],
                "nextPageToken": "PAGE2",
            },
        ),
        httpx.Response(200, json={"items": [{"contentDetails": {"videoId": "v2"}}]}),
    ]
    yt = _client()
    ids = await yt.existing_video_ids("PL123")
    assert ids == {"v1", "v2"}
