"""Per-key token-bucket rate limiting.

Used to bound how fast a single authenticated user can drive the
quota-consuming tools (see CLAUDE.md → Security: "apply per-user rate
limiting"). Keyed by the user's ``subject`` so one user cannot exhaust the
shared daily YouTube quota — or hammer the upstream API — on everyone's behalf.

In-memory and thread-safe, matching the other shared services. Like the token
store, this resets on restart and does not span replicas; that is acceptable
for v0.1 and the seam is simple to back with a shared store later.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class _Bucket:
    tokens: float
    updated_at: float


class RateLimiter:
    """Fixed-rate token bucket per key.

    A key may make up to ``per_minute`` requests in a steady minute, with
    bursts up to that same capacity. Buckets are kept in an LRU map bounded by
    ``max_keys`` so the limiter's own memory cannot grow without bound.
    """

    def __init__(
        self,
        per_minute: int,
        *,
        max_keys: int = 10_000,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._capacity = float(max(1, per_minute))
        self._refill_per_sec = self._capacity / 60.0
        self._max_keys = max(1, max_keys)
        self._now = now
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def allow(self, key: str) -> bool:
        """Consume one token for ``key``; return ``False`` if none available."""
        now = self._now()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = _Bucket(tokens=self._capacity, updated_at=now)
                self._buckets[key] = bucket
            else:
                elapsed = max(0.0, now - bucket.updated_at)
                bucket.tokens = min(self._capacity, bucket.tokens + elapsed * self._refill_per_sec)
                bucket.updated_at = now
            self._buckets.move_to_end(key)
            while len(self._buckets) > self._max_keys:
                self._buckets.popitem(last=False)

            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                return True
            return False
