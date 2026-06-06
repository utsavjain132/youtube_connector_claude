"""Tests for quota accounting + guards."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.errors import QuotaExceeded
from app.youtube.quota import QuotaTracker, estimate_build_cost


def test_charge_decrements_remaining() -> None:
    q = QuotaTracker(daily_limit=1000)
    q.charge(100, operation="search")
    assert q.remaining() == 900
    assert q.used_today == 100


def test_refuses_when_insufficient() -> None:
    q = QuotaTracker(daily_limit=120)
    q.charge(100, operation="search")
    with pytest.raises(QuotaExceeded):
        q.charge(100, operation="search")
    # The failed charge must not have been applied.
    assert q.remaining() == 20


def test_floor_is_respected() -> None:
    q = QuotaTracker(daily_limit=1000, floor=200)
    assert q.remaining() == 800
    with pytest.raises(QuotaExceeded):
        q.charge(801, operation="big")


def test_resets_on_new_day() -> None:
    day = datetime(2026, 6, 6, 12, 0, tzinfo=UTC)
    clock = {"now": day}
    q = QuotaTracker(daily_limit=1000, now=lambda: clock["now"])
    q.charge(900, operation="search")
    assert q.remaining() == 100
    clock["now"] = day + timedelta(days=1)
    assert q.remaining() == 1000


def test_refund_returns_units() -> None:
    q = QuotaTracker(daily_limit=1000)
    q.charge(100, operation="search")
    q.refund(100)
    assert q.remaining() == 1000


def test_estimate_matches_claude_md_example() -> None:
    # 20 songs: 20*100 search + 50 create + 20*50 adds = 3050 (CLAUDE.md).
    assert estimate_build_cost(num_searches=20, num_adds=20, create=True) == 3050
