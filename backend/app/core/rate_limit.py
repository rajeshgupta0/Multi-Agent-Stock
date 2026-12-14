"""Small sliding-window rate limiter.

The in-memory backend is per-process: fine for a single uvicorn worker and for tests.
For several workers, implement `RateLimiter` on Redis (REDIS_URL) and swap it in
`get_rate_limiter`.
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    retry_after_seconds: int


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitResult: ...

    async def reset(self) -> None: ...


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}

    async def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.monotonic()
        window_start = now - window_seconds
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= window_start:
            hits.popleft()
        if len(hits) >= limit:
            retry = max(1, math.ceil(hits[0] + window_seconds - now))
            return RateLimitResult(allowed=False, retry_after_seconds=retry)
        hits.append(now)
        return RateLimitResult(allowed=True, retry_after_seconds=0)

    async def reset(self) -> None:
        self._hits.clear()


class RedisRateLimiter:
    """Sliding window on a Redis sorted set: shared by all workers/processes."""

    def __init__(self, url: str) -> None:
        import redis.asyncio as redis  # optional dependency ("redis" extra)

        self._redis = redis.from_url(url)
        self._prefix = "stocksage:ratelimit:"

    async def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.time()
        k = self._prefix + key
        member = f"{now:.6f}"
        pipe = self._redis.pipeline()
        pipe.zremrangebyscore(k, 0, now - window_seconds)
        pipe.zcard(k)
        pipe.zrange(k, 0, 0, withscores=True)
        _, count, oldest = await pipe.execute()
        if int(count) >= limit:
            first = float(oldest[0][1]) if oldest else now
            return RateLimitResult(False, max(1, math.ceil(first + window_seconds - now)))
        await self._redis.zadd(k, {member: now})
        await self._redis.expire(k, window_seconds + 1)
        return RateLimitResult(allowed=True, retry_after_seconds=0)

    async def reset(self) -> None:
        async for key in self._redis.scan_iter(self._prefix + "*"):
            await self._redis.delete(key)


_limiter: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    """Redis-backed when REDIS_URL is set (and redis is installed), else in-memory."""
    global _limiter
    if _limiter is None:
        from app.core.config import get_settings

        url = get_settings().REDIS_URL
        if url:
            try:
                _limiter = RedisRateLimiter(url)
            except ImportError:
                _limiter = InMemoryRateLimiter()
        else:
            _limiter = InMemoryRateLimiter()
    return _limiter
