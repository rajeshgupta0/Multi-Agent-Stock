"""Chooses providers by capability and exchange, in a fixed fallback order, and logs which
provider served each request."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from functools import lru_cache
from typing import TypeVar

import structlog

from app.core.cache import Cache, get_cache
from app.core.config import Settings, get_settings
from app.core.markets import Exchange
from app.providers.base import (
    Capability,
    MarketDataProvider,
    ProviderNoDataError,
    ProviderNotSupportedError,
    ProviderResult,
    ProviderUnavailableError,
    SecurityMatch,
)
from app.providers.circuit import breaker
from app.providers.fmp_provider import FMPProvider
from app.providers.http import ProviderHttpClient
from app.providers.sec_edgar_provider import SecEdgarProvider
from app.providers.yfinance_provider import YFinanceProvider

logger = structlog.get_logger(__name__)
T = TypeVar("T")

# Fallback order per capability (first enabled provider that supports the exchange wins).
DEFAULT_ORDER: dict[Capability, tuple[str, ...]] = {
    Capability.SEARCH: ("fmp", "yfinance", "sec_edgar"),
    Capability.STATEMENTS: ("fmp", "sec_edgar", "yfinance"),
    Capability.PROFILE: ("yfinance", "sec_edgar"),
    Capability.PRICE_HISTORY: ("yfinance",),
    Capability.QUOTE: ("yfinance",),
}


class ProviderRegistry:
    def __init__(
        self,
        providers: Sequence[MarketDataProvider],
        order: dict[Capability, tuple[str, ...]] | None = None,
    ) -> None:
        self._by_name = {p.name: p for p in providers}
        self._order = order or DEFAULT_ORDER

    @property
    def provider_names(self) -> list[str]:
        return list(self._by_name)

    def candidates(
        self, capability: Capability, exchange: Exchange | None = None
    ) -> list[MarketDataProvider]:
        names = self._order.get(capability, ())
        ordered = [self._by_name[n] for n in names if n in self._by_name]
        ordered += [p for p in self._by_name.values() if p not in ordered]
        return [p for p in ordered if p.supports(capability, exchange)]

    async def run(
        self,
        capability: Capability,
        exchange: Exchange | None,
        call: Callable[[MarketDataProvider], Awaitable[ProviderResult[T]]],
        *,
        accept: Callable[[ProviderResult[T]], bool] = lambda _: True,
    ) -> ProviderResult[T]:
        """Try providers in order. Falls through on unavailable / unsupported / no data, or
        when `accept` rejects a result. Raises ProviderUnavailableError if any provider was
        unreachable and none succeeded; ProviderNoDataError if all answered with no data."""
        providers = self.candidates(capability, exchange)
        if not providers:
            raise ProviderNotSupportedError("registry", f"no provider for {capability}")
        unavailable: list[tuple[str, str]] = []
        last_result: ProviderResult[T] | None = None
        for provider in providers:
            circuit = breaker(provider.name)
            if not circuit.allow():
                unavailable.append(
                    (provider.name, f"circuit open (retry in {circuit.retry_after():.0f} s)")
                )
                logger.info("provider_skipped_circuit_open", provider=provider.name)
                continue
            start = time.perf_counter()
            try:
                result = await call(provider)
            except ProviderUnavailableError as exc:
                circuit.record_failure(exc.message)
                unavailable.append((provider.name, exc.message))
                logger.warning(
                    "provider_unavailable",
                    provider=provider.name,
                    capability=capability.value,
                    reason=exc.message,
                )
                continue
            except ProviderNoDataError:
                circuit.record_success()  # reachable, just nothing to return
                continue
            except ProviderNotSupportedError:
                continue
            circuit.record_success()
            last_result = result
            if not accept(result):
                continue
            logger.info(
                "provider_served",
                provider=provider.name,
                capability=capability.value,
                exchange=exchange.value if exchange else None,
                duration_ms=round((time.perf_counter() - start) * 1000, 1),
            )
            return result
        if last_result is not None:
            return last_result
        if unavailable:
            raise ProviderUnavailableError(
                ",".join(n for n, _ in unavailable),
                "; ".join(f"{n}: {reason}" for n, reason in unavailable),
            )
        raise ProviderNoDataError("registry", f"no data for {capability}")

    async def search(
        self, query: str, exchanges: frozenset[Exchange]
    ) -> ProviderResult[list[SecurityMatch]]:
        """Search across providers that cover at least one requested exchange. An empty
        answer falls through to the next provider."""
        providers = [p for p in self.candidates(Capability.SEARCH) if p.exchanges & exchanges]
        if not providers:
            raise ProviderNotSupportedError("registry", "no search provider configured")
        sub = ProviderRegistry(providers, self._order)
        return await sub.run(
            Capability.SEARCH,
            None,
            lambda p: p.search(query, exchanges & p.exchanges),
            accept=lambda r: bool(r.data),
        )


def build_registry(settings: Settings, cache: Cache) -> ProviderRegistry:
    ttl = settings.CACHE_TTL_SECONDS
    providers: list[MarketDataProvider] = [YFinanceProvider(cache, ttl)]
    if settings.FMP_API_KEY:
        providers.append(
            FMPProvider(
                settings.FMP_API_KEY.get_secret_value(),
                ProviderHttpClient("fmp", cache=cache, ttl_seconds=ttl),
            )
        )
    if settings.SEC_USER_AGENT:
        providers.append(
            SecEdgarProvider(
                ProviderHttpClient(
                    "sec_edgar",
                    cache=cache,
                    ttl_seconds=ttl,
                    headers={"User-Agent": settings.SEC_USER_AGENT, "Accept": "application/json"},
                )
            )
        )
    return ProviderRegistry(providers)


@lru_cache
def get_provider_registry() -> ProviderRegistry:
    return build_registry(get_settings(), get_cache())
