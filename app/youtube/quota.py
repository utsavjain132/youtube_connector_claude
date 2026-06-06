"""Quota accounting + guards for the YouTube Data API.

The Data API grants ~10,000 units/day. ``search.list`` is the expensive call
(100 units), so we account for every call locally and refuse *before* starting
an operation that cannot finish — rather than failing halfway through.

This tracker is a local safety estimate. YouTube resets quota at midnight
Pacific Time; we reset on the UTC date boundary to stay dependency-free, and
treat an upstream ``quotaExceeded`` 403 as the authoritative signal.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime

from app.errors import QuotaExceeded

# Per-operation unit costs (CLAUDE.md → YouTube Data API quota).
COST_SEARCH = 100  # search.list
COST_PLAYLIST_INSERT = 50  # playlists.insert
COST_PLAYLIST_ITEM_INSERT = 50  # playlistItems.insert (per item)
COST_PLAYLIST_LIST = 1  # playlists.list
COST_PLAYLIST_ITEM_LIST = 1  # playlistItems.list
COST_VIDEO_LIST = 1  # videos.list


def _utc_now() -> datetime:
    return datetime.now(UTC)


class QuotaTracker:
    """Thread-safe in-process accounting of consumed quota units."""

    def __init__(
        self,
        daily_limit: int,
        floor: int = 0,
        *,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._daily_limit = daily_limit
        self._floor = floor
        self._now = now
        self._lock = threading.Lock()
        self._used = 0
        self._day: date = now().date()

    def _maybe_reset(self) -> None:
        today = self._now().date()
        if today != self._day:
            self._day = today
            self._used = 0

    @property
    def used_today(self) -> int:
        with self._lock:
            self._maybe_reset()
            return self._used

    def remaining(self) -> int:
        """Units still available before hitting the configured floor."""
        with self._lock:
            self._maybe_reset()
            return max(0, self._daily_limit - self._floor - self._used)

    def can_afford(self, units: int) -> bool:
        return self.remaining() >= units

    def charge(self, units: int, *, operation: str = "operation") -> None:
        """Reserve ``units`` of quota, or raise :class:`QuotaExceeded`.

        Charge *before* performing the upstream call so a partially-completed
        batch never blows the budget unexpectedly.
        """
        if units < 0:
            raise ValueError("units must be non-negative")
        with self._lock:
            self._maybe_reset()
            available = self._daily_limit - self._floor - self._used
            if units > available:
                raise QuotaExceeded(
                    f"{operation} needs {units} quota units but only {max(0, available)} "
                    f"remain today (daily limit {self._daily_limit}). Try again after the "
                    f"quota resets, or run a smaller request."
                )
            self._used += units

    def refund(self, units: int) -> None:
        """Return reserved units after a call that did not actually run."""
        with self._lock:
            self._maybe_reset()
            self._used = max(0, self._used - units)


def estimate_build_cost(num_searches: int, num_adds: int, *, create: bool = True) -> int:
    """Estimate units for a search+create+add flow.

    ``num_searches`` x search.list + optional playlists.insert + ``num_adds`` x
    playlistItems.insert. Mirrors the worked example in CLAUDE.md.
    """
    total = num_searches * COST_SEARCH + num_adds * COST_PLAYLIST_ITEM_INSERT
    if create:
        total += COST_PLAYLIST_INSERT
    return total
