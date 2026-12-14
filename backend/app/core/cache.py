"""TTL cache for provider responses: Redis when REDIS_URL is set, otherwise in-process.

Values are strings (JSON). Never cache secrets: keys are built from provider, symbol and
non-secret params only.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from functools import lru_cache
from typing import Any, Protocol

import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


class Cache(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...

    async def clear(self) -> None: ...


class InMemoryTTLCache:
    """Per-process LRU cache with expiry."""

    def __init__(self, max_entries: int = 2048) -> None:
        self._data: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._max = max_entries

    async def get(self, key: str) -> str | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires <= time.monotonic():
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        self._data[key] = (time.monotonic() + ttl_seconds, value)
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)

    async def clear(self) -> None:
        self._data.clear()


class RedisCache:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis_asyncio  # optional dependency: pip install .[redis]

        self._client = redis_asyncio.from_url(url, decode_responses=True)

    async def get(self, key: str) -> str | None:
        value = await self._client.get(key)
        return str(value) if value is not None else None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if ttl_seconds > 0:
            await self._client.set(key, value, ex=ttl_seconds)

    async def clear(self) -> None:
        async for key in self._client.scan_iter("md:*"):
            await self._client.delete(key)


def cache_key(provider: str, symbol: str, params: dict[str, Any] | None = None) -> str:
    digest = hashlib.sha256(
        json.dumps(params or {}, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:20]
    return f"md:{provider}:{symbol.upper()}:{digest}"


@lru_cache
def get_cache() -> Cache:
    url = get_settings().REDIS_URL
    if url:
        try:
            return RedisCache(url)
        except ImportError:
            logger.warning("redis_not_installed_using_memory_cache")
    return InMemoryTTLCache()
