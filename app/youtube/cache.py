"""In-memory TTL + LRU cache for search results.

``search.list`` is the expensive YouTube call (100 units). Caching its results
keyed by a normalized query lets repeat searches cost **zero** quota for the
TTL window — the single biggest lever on this server's daily budget
(see CLAUDE.md → YouTube Data API quota).

The cache is process-wide and shared across users: a search query is not
user-specific (results depend only on the query, not on who asked), and the
returned tracks contain no per-user data. It is thread-safe to match the rest
of the shared services (``QuotaTracker``, ``TokenStore``).

Nothing user-identifying is stored here — only public query strings and the
public video metadata they return.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from app.models import Track


def normalize_query(query: str) -> str:
    """Canonical cache key for a query: trimmed, collapsed, lower-cased.

    ``"  Daft   Punk "`` and ``"daft punk"`` should hit the same entry.
    """
    return " ".join(query.split()).casefold()


@dataclass
class _Entry:
    tracks: list[Track]
    count: int  # how many results were fetched for this entry
    expires_at: float


class SearchCache:
    """Thread-safe TTL cache with LRU eviction, keyed by normalized query.

    Entries record how many results were fetched (``count``). A lookup for
    ``n`` results is a hit only when a fresh entry holds at least ``n`` tracks;
    the first ``n`` are returned (YouTube's top-``n`` is a prefix of top-``m``
    for ``m >= n``). A request for more than was cached misses and refetches.
    """

    def __init__(
        self,
        ttl_seconds: int,
        max_entries: int,
        *,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max(1, max_entries)
        self._now = now
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, _Entry] = OrderedDict()

    def get(self, query: str, n: int) -> list[Track] | None:
        """Return cached tracks for ``query`` if a fresh entry covers ``n``."""
        key = normalize_query(query)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.expires_at <= self._now():
                del self._entries[key]
                return None
            if entry.count < n:
                return None
            self._entries.move_to_end(key)  # mark as recently used
            return list(entry.tracks[:n])

    def put(self, query: str, n: int, tracks: list[Track]) -> None:
        """Cache ``tracks`` for ``query`` (fetched with limit ``n``)."""
        key = normalize_query(query)
        with self._lock:
            self._entries[key] = _Entry(
                tracks=list(tracks),
                count=n,
                expires_at=self._now() + self._ttl,
            )
            self._entries.move_to_end(key)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)  # evict least-recently-used
