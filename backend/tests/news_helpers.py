"""Mock HTTP routing for news sources: every request is answered from tests/fixtures/news
(SYNTHETIC responses in each source's format). No network."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from app.core.markets import Exchange
from app.providers.news.registry import NewsSources, UnconfiguredSource
from app.providers.news.sources import (
    FinnhubProvider,
    GdeltProvider,
    NewsApiProvider,
    RssFeedProvider,
    SecFilingsProvider,
    YFinanceNewsProvider,
)
from tests.provider_helpers import make_http

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "news"
NSE_FEED = "https://feeds.example.test/nse.xml"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fixture_json(name: str) -> Any:
    return json.loads(fixture_text(name))


def router(
    overrides: dict[str, httpx.Response] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Route by host/path to a fixture. `overrides` maps a host to a canned response."""
    overrides = overrides or {}

    def handler(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host in overrides:
            return overrides[host]
        if host == "newsapi.org":
            q = request.url.params.get("q", "")
            return httpx.Response(
                200,
                text=fixture_text("tcs_newsapi.json" if "Tata" in q else "newsapi_infosys.json"),
            )
        if host == "api.gdeltproject.org":
            return httpx.Response(200, text=fixture_text("gdelt_infosys.json"))
        if host == "finnhub.io":
            return httpx.Response(200, text=fixture_text("finnhub_infy.json"))
        if host == "www.sec.gov" and path.endswith("company_tickers_exchange.json"):
            return httpx.Response(200, text=fixture_text("sec_tickers.json"))
        if host == "data.sec.gov" and path.startswith("/submissions/"):
            return httpx.Response(200, text=fixture_text("sec_submissions_infy.json"))
        if host == "feeds.example.test":
            return httpx.Response(200, text=fixture_text("nse_announcements.xml"))
        if host == "ir.example.test":
            return httpx.Response(200, text=fixture_text("ir_feed.atom"))
        return httpx.Response(404)

    return handler


def make_sources(
    handler: Callable[[httpx.Request], httpx.Response] | None = None,
    *,
    yfinance_items: list[dict[str, Any]] | None = None,
    include: tuple[str, ...] = ("newsapi", "gdelt", "finnhub", "sec", "nse", "yfinance"),
) -> NewsSources:
    h = handler or router()
    s = NewsSources()
    if "newsapi" in include:
        s.primary.append(NewsApiProvider(make_http(h, "newsapi")))
    if "finnhub" in include:
        s.primary.append(FinnhubProvider("test-key", make_http(h, "finnhub")))
    if "gdelt" in include:
        s.primary.append(GdeltProvider(make_http(h, "gdelt"), min_interval_seconds=0))
    if "yfinance" in include:
        items = yfinance_items if yfinance_items is not None else fixture_json("yfinance_news.json")
        s.fallback.append(YFinanceNewsProvider(loader=lambda _ps: items))
    if "sec" in include:
        s.official.append(SecFilingsProvider(make_http(h, "sec_edgar_filings")))
    if "nse" in include:
        s.official.append(
            RssFeedProvider(
                "nse_announcements",
                make_http(h, "nse_announcements"),
                source_name="NSE",
                exchange=Exchange.NSE,
                exchange_feed_url=NSE_FEED,
            )
        )
    s.unconfigured.append(
        UnconfiguredSource(
            "bse_announcements",
            "official",
            "BSE corporate announcements: no published feed configured",
        )
    )
    return s
