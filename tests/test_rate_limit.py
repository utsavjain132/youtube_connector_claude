"""Tests for the per-key token-bucket rate limiter."""

from __future__ import annotations

from app.rate_limit import RateLimiter


def test_allows_up_to_capacity_then_blocks() -> None:
    rl = RateLimiter(per_minute=3, now=lambda: 0.0)
    assert [rl.allow("u") for _ in range(3)] == [True, True, True]
    assert rl.allow("u") is False  # bucket empty


def test_keys_are_isolated() -> None:
    rl = RateLimiter(per_minute=1, now=lambda: 0.0)
    assert rl.allow("u1") is True
    assert rl.allow("u2") is True  # different user, own bucket
    assert rl.allow("u1") is False


def test_refills_over_time() -> None:
    clock = {"t": 0.0}
    rl = RateLimiter(per_minute=60, now=lambda: clock["t"])  # 1 token/sec
    for _ in range(60):
        assert rl.allow("u") is True
    assert rl.allow("u") is False
    clock["t"] = 2.0  # ~2 tokens refilled
    assert rl.allow("u") is True
    assert rl.allow("u") is True
    assert rl.allow("u") is False


def test_bucket_map_bounded_by_max_keys() -> None:
    rl = RateLimiter(per_minute=1, max_keys=2, now=lambda: 0.0)
    for k in ("a", "b", "c"):
        rl.allow(k)
    # 'a' should have been evicted, so it starts fresh (full bucket) again.
    assert rl.allow("a") is True
