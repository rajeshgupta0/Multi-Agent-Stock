"""Builds the news providers that are enabled by configuration, and records the ones that are
not (so the API can report them as data gaps rather than silently skipping them)."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from app.core.cache import Cache, get_cache
from app.core.config import Settings, get_settings
from app.core.markets import Exchange
from app.providers.http import ProviderHttpClient
from app.providers.news.base import NewsKind, NewsProvider
from app.providers.news.sources import (
    FinnhubProvider,
    GdeltProvider,
    NewsApiProvider,
    RssFeedProvider,
    SecFilingsProvider,
    YFinanceNewsProvider,
)

USER_AGENT = "StockSage/0.1 (research application)"


@dataclass(frozen=True)
class UnconfiguredSource:
    name: str
    kind: NewsKind
    reason: str
    exchanges: frozenset[Exchange] = frozenset(Exchange)  # where it could have been used


@dataclass
class NewsSources:
    primary: list[NewsProvider] = field(default_factory=list)  # news APIs, run together
    fallback: list[NewsProvider] = field(default_factory=list)  # only if primary found nothing
    official: list[NewsProvider] = field(default_factory=list)
    unconfigured: list[UnconfiguredSource] = field(default_factory=list)


def build_news_sources(settings: Settings, cache: Cache) -> NewsSources:
    ttl = settings.NEWS_TTL_SECONDS

    def http(name: str, headers: dict[str, str] | None = None) -> ProviderHttpClient:
        return ProviderHttpClient(
            name,
            cache=cache,
            ttl_seconds=ttl,
            headers={"User-Agent": USER_AGENT, **(headers or {})},
        )

    s = NewsSources()
    if settings.NEWSAPI_KEY:
        s.primary.append(
            NewsApiProvider(http("newsapi", {"X-Api-Key": settings.NEWSAPI_KEY.get_secret_value()}))
        )
    else:
        s.unconfigured.append(UnconfiguredSource("newsapi", "news", "NEWSAPI_KEY not set"))
    if settings.FINNHUB_API_KEY:
        s.primary.append(
            FinnhubProvider(settings.FINNHUB_API_KEY.get_secret_value(), http("finnhub"))
        )
    else:
        s.unconfigured.append(UnconfiguredSource("finnhub", "news", "FINNHUB_API_KEY not set"))
    if settings.NEWS_GDELT_ENABLED:
        s.primary.append(GdeltProvider(http("gdelt")))
    else:
        s.unconfigured.append(
            UnconfiguredSource("gdelt", "news", "disabled (NEWS_GDELT_ENABLED=false)")
        )
    if settings.NEWS_YFINANCE_FALLBACK:
        s.fallback.append(YFinanceNewsProvider())

    if settings.SEC_USER_AGENT:
        s.official.append(
            SecFilingsProvider(
                ProviderHttpClient(
                    "sec_edgar_filings",
                    cache=cache,
                    ttl_seconds=ttl,
                    headers={"User-Agent": settings.SEC_USER_AGENT, "Accept": "application/json"},
                )
            )
        )
    else:
        s.unconfigured.append(
            UnconfiguredSource(
                "sec_edgar_filings",
                "official",
                "SEC_USER_AGENT not set (required by SEC)",
                frozenset({Exchange.NYSE, Exchange.NASDAQ}),
            )
        )
    for exchange, url, label in (
        (Exchange.NSE, settings.NSE_ANNOUNCEMENTS_RSS_URL, "NSE"),
        (Exchange.BSE, settings.BSE_ANNOUNCEMENTS_RSS_URL, "BSE"),
    ):
        name = f"{label.lower()}_announcements"
        if url:
            s.official.append(
                RssFeedProvider(
                    name, http(name), source_name=label, exchange=exchange, exchange_feed_url=url
                )
            )
        else:
            s.unconfigured.append(
                UnconfiguredSource(
                    name,
                    "official",
                    f"{label} corporate announcements: no published feed configured "
                    f"({label}_ANNOUNCEMENTS_RSS_URL); the site is not scraped",
                    frozenset({exchange}),
                )
            )
    if settings.NEWS_IR_RSS_FEEDS:
        s.official.append(
            RssFeedProvider(
                "investor_relations_rss",
                http("investor_relations_rss"),
                source_name="Investor relations",
                company_feeds=settings.NEWS_IR_RSS_FEEDS,
            )
        )
    else:
        s.unconfigured.append(
            UnconfiguredSource(
                "investor_relations_rss",
                "official",
                "no investor-relations feeds configured (NEWS_IR_RSS_FEEDS)",
            )
        )
    return s


@lru_cache
def get_news_sources() -> NewsSources:
    return build_news_sources(get_settings(), get_cache())
