"""Shared HTTP layer for providers: 10 s timeout, retries with backoff on 429/5xx/network
errors, and a TTL cache. API keys are stripped from anything logged or recorded."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

import httpx
import structlog
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from tenacity.wait import WaitBaseT

from app.core.cache import Cache, cache_key
from app.providers.base import ProviderNoDataError, ProviderUnavailableError

logger = structlog.get_logger(__name__)

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_ATTEMPTS = 3
SECRET_PARAMS = frozenset({"apikey", "api_key", "token", "key"})


class _RetryableError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def public_url(url: str, params: Mapping[str, Any] | None) -> str:
    """URL with secret query params removed — safe to log and to store as source_url."""
    safe = {k: v for k, v in (params or {}).items() if k.lower() not in SECRET_PARAMS}
    return f"{url}?{urlencode(safe)}" if safe else url


class ProviderHttpClient:
    def __init__(
        self,
        provider: str,
        *,
        cache: Cache,
        ttl_seconds: int,
        headers: Mapping[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        attempts: int = DEFAULT_ATTEMPTS,
        wait: WaitBaseT | None = None,
    ) -> None:
        self.provider = provider
        self._cache = cache
        self._ttl = ttl_seconds
        self._attempts = attempts
        self._wait = wait or wait_exponential(multiplier=0.5, min=0.5, max=8)
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            headers=dict(headers or {}),
            transport=transport,
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        cache_symbol: str = "-",
        ttl_seconds: int | None = None,
    ) -> Any:
        """GET and decode JSON. Raises ProviderNoDataError on 404, ProviderUnavailableError
        on anything else that is not a 2xx after retries."""
        text = await self._get(url, params, cache_symbol, ttl_seconds, kind="json")
        return json.loads(text)

    async def get_text(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        cache_symbol: str = "-",
        ttl_seconds: int | None = None,
    ) -> str:
        """GET a text body (e.g. an RSS/Atom feed), with the same retries, timeout and cache."""
        return await self._get(url, params, cache_symbol, ttl_seconds, kind="text")

    async def _get(
        self,
        url: str,
        params: Mapping[str, Any] | None,
        cache_symbol: str,
        ttl_seconds: int | None,
        *,
        kind: str,
    ) -> str:
        safe_url = public_url(url, params)
        key = cache_key(self.provider, cache_symbol, {"url": safe_url, "kind": kind})
        cached = await self._cache.get(key)
        if cached is not None:
            return cached

        body = ""
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._attempts),
                wait=self._wait,
                retry=retry_if_exception_type(_RetryableError),
                reraise=False,
            ):
                with attempt:
                    body = await self._request(url, params, safe_url, kind)
        except RetryError as exc:
            last = exc.last_attempt.exception()
            reason = last.reason if isinstance(last, _RetryableError) else "unknown error"
            logger.warning(
                "provider_http_failed", provider=self.provider, url=safe_url, reason=reason
            )
            raise ProviderUnavailableError(self.provider, reason) from exc

        await self._cache.set(key, body, self._ttl if ttl_seconds is None else ttl_seconds)
        return body

    async def _request(
        self, url: str, params: Mapping[str, Any] | None, safe_url: str, kind: str
    ) -> str:
        try:
            response = await self._client.get(url, params=dict(params or {}))
        except httpx.TimeoutException as exc:
            raise _RetryableError("timeout") from exc
        except httpx.TransportError as exc:
            raise _RetryableError(f"network error: {type(exc).__name__}") from exc

        status = response.status_code
        if status == 429 or status >= 500:
            raise _RetryableError(f"HTTP {status}")
        if status == 404:
            raise ProviderNoDataError(self.provider, f"not found: {safe_url}")
        if status >= 400:
            # 401/403 etc.: bad or missing credentials, or blocked — retrying will not help.
            raise ProviderUnavailableError(self.provider, f"HTTP {status}")
        if kind == "json":
            try:
                return json.dumps(response.json())
            except ValueError as exc:
                raise ProviderUnavailableError(self.provider, "invalid JSON response") from exc
        return response.text
