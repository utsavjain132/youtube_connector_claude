"""Tests for the in-memory search cache (TTL, LRU, count-aware hits)."""

from __future__ import annotations

from app.models import Track
from app.youtube.cache import SearchCache, normalize_query


def _track(vid: str) -> Track:
    return Track(video_id=vid, title=vid, channel="c", url=f"http://x/{vid}")


def test_normalize_query_collapses_and_casefolds() -> None:
    assert normalize_query("  Daft   Punk ") == normalize_query("daft punk")


def test_hit_returns_copy_and_costs_nothing_to_get() -> None:
    cache = SearchCache(ttl_seconds=100, max_entries=8, now=lambda: 0.0)
    cache.put("hello", 2, [_track("a"), _track("b")])
    got = cache.get("hello", 2)
    assert got is not None and [t.video_id for t in got] == ["a", "b"]
    # Mutating the returned list must not corrupt the cached entry.
    got.clear()
    assert cache.get("hello", 2) is not None


def test_miss_when_requesting_more_than_cached() -> None:
    cache = SearchCache(ttl_seconds=100, max_entries=8, now=lambda: 0.0)
    cache.put("q", 1, [_track("a")])
    assert cache.get("q", 1) is not None
    assert cache.get("q", 2) is None  # cached only 1, asked for 2 -> refetch


def test_returns_prefix_when_cached_more_than_requested() -> None:
    cache = SearchCache(ttl_seconds=100, max_entries=8, now=lambda: 0.0)
    cache.put("q", 3, [_track("a"), _track("b"), _track("c")])
    got = cache.get("q", 2)
    assert got is not None and [t.video_id for t in got] == ["a", "b"]


def test_entry_expires_after_ttl() -> None:
    clock = {"t": 0.0}
    cache = SearchCache(ttl_seconds=10, max_entries=8, now=lambda: clock["t"])
    cache.put("q", 1, [_track("a")])
    clock["t"] = 9.0
    assert cache.get("q", 1) is not None
    clock["t"] = 11.0
    assert cache.get("q", 1) is None


def test_lru_eviction_past_max_entries() -> None:
    cache = SearchCache(ttl_seconds=100, max_entries=2, now=lambda: 0.0)
    cache.put("a", 1, [_track("a")])
    cache.put("b", 1, [_track("b")])
    cache.get("a", 1)  # touch 'a' so 'b' becomes least-recently-used
    cache.put("c", 1, [_track("c")])  # evicts 'b'
    assert cache.get("a", 1) is not None
    assert cache.get("c", 1) is not None
    assert cache.get("b", 1) is None
