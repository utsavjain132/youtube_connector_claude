"""Async wrapper around the YouTube Data API v3.

All business logic for talking to YouTube lives here; tool handlers stay thin.
Every method charges the :class:`QuotaTracker` *before* the call and maps
upstream failures onto the domain error classes in :mod:`app.errors`.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx

from app.errors import (
    AuthExpired,
    NotFound,
    QuotaExceeded,
    RateLimited,
    UpstreamError,
)
from app.models import MAX_RESULTS_CAP, Playlist, Privacy, Track
from app.youtube.cache import SearchCache
from app.youtube.quota import (
    COST_PLAYLIST_INSERT,
    COST_PLAYLIST_ITEM_INSERT,
    COST_PLAYLIST_ITEM_LIST,
    COST_PLAYLIST_LIST,
    COST_SEARCH,
    QuotaTracker,
)

API_BASE = "https://www.googleapis.com/youtube/v3"
_MAX_RETRIES = 3
_WATCH_URL = "https://www.youtube.com/watch?v="
_PLAYLIST_URL = "https://www.youtube.com/playlist?list="


class YouTubeClient:
    """Per-request client bound to one user's Google access token."""

    def __init__(
        self,
        access_token: str,
        quota: QuotaTracker,
        *,
        http: httpx.AsyncClient,
        cache: SearchCache | None = None,
    ) -> None:
        self._token = access_token
        self._quota = quota
        self._http = http
        self._cache = cache

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    # -- low-level request with retry + error mapping ----------------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(_MAX_RETRIES):
            try:
                resp = await self._http.request(
                    method,
                    f"{API_BASE}{path}",
                    params=params,
                    json=json,
                    headers=self._headers,
                )
            except httpx.HTTPError as exc:  # network-level failure
                last_exc = UpstreamError(f"Could not reach YouTube: {exc}")
                await self._backoff(attempt)
                continue

            if resp.status_code < 400:
                if resp.status_code == 204 or not resp.content:
                    return {}
                return resp.json()  # type: ignore[no-any-return]

            mapped = self._map_error(resp)
            # Retry only transient errors (429 / 5xx) with backoff + jitter.
            if isinstance(mapped, (RateLimited, UpstreamError)) and attempt < _MAX_RETRIES - 1:
                last_exc = mapped
                await self._backoff(attempt)
                continue
            raise mapped

        raise last_exc or UpstreamError("YouTube request failed after retries")

    async def _charged_request(
        self,
        units: int,
        operation: str,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Charge quota, then run the request, refunding if it never lands.

        Quota is charged *before* the call so a batch can't overrun the budget
        (see :class:`QuotaTracker`). But if the call ultimately fails, those
        units were never actually consumed upstream — refund them so the local
        estimate doesn't drift pessimistic and refuse affordable work later.
        """
        self._quota.charge(units, operation=operation)
        try:
            return await self._request(method, path, params=params, json=json)
        except Exception:
            self._quota.refund(units)
            raise

    @staticmethod
    async def _backoff(attempt: int) -> None:
        delay = (2**attempt) * 0.5 + random.uniform(0, 0.5)
        await asyncio.sleep(delay)

    @staticmethod
    def _map_error(resp: httpx.Response) -> Exception:
        try:
            payload = resp.json()
            err = payload.get("error", {})
            reason = ""
            if isinstance(err.get("errors"), list) and err["errors"]:
                reason = err["errors"][0].get("reason", "")
            message = err.get("message", resp.text[:200])
        except Exception:  # defensive: error body may not be JSON
            reason, message = "", resp.text[:200]

        status = resp.status_code
        if status == 401:
            return AuthExpired("Your YouTube authorization has expired. Please reconnect.")
        if status == 403 and reason in {"quotaExceeded", "dailyLimitExceeded"}:
            return QuotaExceeded("YouTube daily API quota exceeded. Try again tomorrow.")
        if status == 403:
            return UpstreamError(f"YouTube refused the request: {message}")
        if status == 404:
            return NotFound(f"Not found: {message}")
        if status == 429:
            return RateLimited("YouTube is rate-limiting requests; backing off.")
        if status >= 500:
            return UpstreamError(f"YouTube server error ({status}).")
        return UpstreamError(f"Unexpected YouTube response ({status}): {message}")

    # -- public operations -------------------------------------------------

    async def search_tracks(self, query: str, max_results: int) -> list[Track]:
        """Search videos for a song/artist. Cost: 100 units (search.list).

        Results are served from the shared :class:`SearchCache` when available;
        a cache hit costs **zero** quota. Misses charge 100 units, fetch, and
        populate the cache for subsequent identical queries.
        """
        n = max(1, min(max_results, MAX_RESULTS_CAP))
        if self._cache is not None:
            cached = self._cache.get(query, n)
            if cached is not None:
                return cached
        data = await self._charged_request(
            COST_SEARCH,
            "search_tracks",
            "GET",
            "/search",
            params={
                "part": "snippet",
                "q": query,
                "type": "video",
                "videoCategoryId": "10",  # Music
                "maxResults": n,
            },
        )
        tracks: list[Track] = []
        for item in data.get("items", []):
            vid = item.get("id", {}).get("videoId")
            snip = item.get("snippet", {})
            if not vid:
                continue
            tracks.append(
                Track(
                    video_id=vid,
                    title=snip.get("title", ""),
                    channel=snip.get("channelTitle", ""),
                    url=f"{_WATCH_URL}{vid}",
                    thumbnail=snip.get("thumbnails", {}).get("default", {}).get("url"),
                )
            )
        if self._cache is not None:
            self._cache.put(query, n, tracks)
        return tracks

    async def create_playlist(
        self, title: str, description: str = "", privacy: Privacy = "private"
    ) -> Playlist:
        """Create an empty playlist. Cost: 50 units (playlists.insert)."""
        data = await self._charged_request(
            COST_PLAYLIST_INSERT,
            "create_playlist",
            "POST",
            "/playlists",
            params={"part": "snippet,status"},
            json={
                "snippet": {"title": title, "description": description},
                "status": {"privacyStatus": privacy},
            },
        )
        pid = data.get("id", "")
        snip = data.get("snippet", {})
        return Playlist(
            playlist_id=pid,
            title=snip.get("title", title),
            description=snip.get("description", description),
            privacy=privacy,
            item_count=0,
            url=f"{_PLAYLIST_URL}{pid}",
        )

    async def list_my_playlists(self, max_results: int) -> list[Playlist]:
        """List the user's playlists. Cost: 1 unit (playlists.list)."""
        n = max(1, min(max_results, MAX_RESULTS_CAP))
        data = await self._charged_request(
            COST_PLAYLIST_LIST,
            "list_my_playlists",
            "GET",
            "/playlists",
            params={"part": "snippet,status,contentDetails", "mine": "true", "maxResults": n},
        )
        playlists: list[Playlist] = []
        for item in data.get("items", []):
            pid = item.get("id", "")
            snip = item.get("snippet", {})
            playlists.append(
                Playlist(
                    playlist_id=pid,
                    title=snip.get("title", ""),
                    description=snip.get("description", ""),
                    privacy=item.get("status", {}).get("privacyStatus", "private"),
                    item_count=item.get("contentDetails", {}).get("itemCount"),
                    url=f"{_PLAYLIST_URL}{pid}",
                )
            )
        return playlists

    async def existing_video_ids(self, playlist_id: str) -> set[str]:
        """Return the set of video IDs already in a playlist (for de-dupe).

        Cost: 1 unit per page (playlistItems.list) — far cheaper than re-search.
        """
        seen: set[str] = set()
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "part": "contentDetails",
                "playlistId": playlist_id,
                "maxResults": 50,
            }
            if page_token:
                params["pageToken"] = page_token
            data = await self._charged_request(
                COST_PLAYLIST_ITEM_LIST,
                "list_playlist_items",
                "GET",
                "/playlistItems",
                params=params,
            )
            for item in data.get("items", []):
                vid = item.get("contentDetails", {}).get("videoId")
                if vid:
                    seen.add(vid)
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return seen

    async def add_video(self, playlist_id: str, video_id: str) -> None:
        """Append one video. Cost: 50 units (playlistItems.insert)."""
        await self._charged_request(
            COST_PLAYLIST_ITEM_INSERT,
            "add_track",
            "POST",
            "/playlistItems",
            params={"part": "snippet"},
            json={
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {"kind": "youtube#video", "videoId": video_id},
                }
            },
        )
