"""Build providers whose HTTP layer is an httpx.MockTransport (no network in tests)."""

from __future__ import annotations

from collections.abc import Callable

import httpx
from tenacity import wait_none

from app.core.cache import InMemoryTTLCache
from app.providers.fmp_provider import FMPProvider
from app.providers.http import ProviderHttpClient
from app.providers.registry import ProviderRegistry

Handler = Callable[[httpx.Request], httpx.Response]


def make_http(
    handler: Handler, provider: str = "fmp", *, ttl_seconds: int = 0, attempts: int = 3
) -> ProviderHttpClient:
    return ProviderHttpClient(
        provider,
        cache=InMemoryTTLCache(),
        ttl_seconds=ttl_seconds,
        transport=httpx.MockTransport(handler),
        attempts=attempts,
        wait=wait_none(),
    )


def make_fmp_registry(handler: Handler) -> ProviderRegistry:
    return ProviderRegistry([FMPProvider("test-key", make_http(handler))])
