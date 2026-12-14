"""Each news source's parser, over mocked HTTP responses stored as fixtures."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from app.core.markets import Exchange
from app.providers.base import ProviderNoDataError, ProviderUnavailableError
from app.providers.news.base import CompanyIdentity
from app.providers.news.sources import (
    FinnhubProvider,
    GdeltProvider,
    NewsApiProvider,
    RssFeedProvider,
    SecFilingsProvider,
    YFinanceNewsProvider,
    parse_yfinance_news,
)
from tests.news_helpers import NSE_FEED, fixture_json, router
from tests.provider_helpers import make_http

START = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
END = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
INFY_NSE = CompanyIdentity("INFY", Exchange.NSE, ("Infosys Limited",), "INE009A01021", "INFY.NS")
INFY_NYSE = CompanyIdentity("INFY", Exchange.NYSE, ("Infosys Limited American Depositary Shares",))
TERMS = ["Infosys", "INFY"]


async def test_newsapi_parsing_and_no_key_in_source_url() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return router()(req)

    http = make_http(handler, "newsapi")
    result = await NewsApiProvider(http).fetch(INFY_NSE, START, END, TERMS)
    headlines = [i.headline for i in result.items]
    assert "[Removed]" not in headlines and len(result.items) == 5
    first = result.items[0]
    assert first.provider == "newsapi" and first.source_name == "Example Wire"
    assert first.published_at == datetime(2026, 12, 2, 6, 30, tzinfo=UTC)
    assert seen[0].url.params["q"] == '"Infosys" OR "INFY"'
    assert seen[0].url.params["searchIn"] == "title,description"
    assert "apikey" not in (result.source_url or "").lower()


async def test_newsapi_error_status_is_unavailable() -> None:
    http = make_http(
        lambda r: httpx.Response(
            200, json={"status": "error", "code": "rateLimited", "message": "Too many requests"}
        ),
        "newsapi",
    )
    with pytest.raises(ProviderUnavailableError, match="Too many requests"):
        await NewsApiProvider(http).fetch(INFY_NSE, START, END, TERMS)


async def test_finnhub_is_company_filtered_and_us_only() -> None:
    p = FinnhubProvider("k", make_http(router(), "finnhub"))
    assert p.not_applicable_reason(INFY_NSE) is not None
    assert p.not_applicable_reason(INFY_NYSE) is None
    result = await p.fetch(INFY_NYSE, START, END, TERMS)
    assert all(i.company_filtered for i in result.items)
    assert result.items[0].published_at == datetime(2026, 12, 3, 13, 0, tzinfo=UTC)
    assert "token" not in (result.source_url or "")


async def test_gdelt_parsing_and_error_text() -> None:
    result = await GdeltProvider(make_http(router(), "gdelt"), 0).fetch(INFY_NSE, START, END, TERMS)
    assert result.items[0].published_at == datetime(2026, 12, 2, 6, 45, tzinfo=UTC)
    assert result.items[0].language == "en" and result.items[0].source_name == "example-wire.test"
    error = make_http(
        lambda r: httpx.Response(200, text="Your search contained a keyword that was too short."),
        "gdelt",
    )
    with pytest.raises(ProviderUnavailableError, match="too short"):
        await GdeltProvider(error, 0).fetch(INFY_NSE, START, END, TERMS)


async def test_sec_filings_forms_and_window() -> None:
    p = SecFilingsProvider(make_http(router(), "sec_edgar_filings"))
    assert p.not_applicable_reason(INFY_NSE) is not None
    result = await p.fetch(INFY_NYSE, START, END, TERMS)
    # 6-K (Dec 1) and 6-K (Nov 20) kept; SC 13G not in the form list; 20-F outside the window.
    assert [i.headline for i in result.items] == [
        "INFOSYS LTD filed 6-K: Quarterly results press release",
        "INFOSYS LTD filed 6-K: Board meeting outcome",
    ]
    first = result.items[0]
    assert first.source_type == "regulatory_filing" and first.company_filtered
    assert (
        first.url
        == "https://www.sec.gov/Archives/edgar/data/1067491/000106749126000101/infy-6k-q2.htm"
    )
    unknown = CompanyIdentity("ZZZZ", Exchange.NASDAQ, ("Nothing Inc",))
    with pytest.raises(ProviderNoDataError):
        await p.fetch(unknown, START, END, ["Nothing"])


async def test_exchange_feed_and_ir_feed() -> None:
    nse = RssFeedProvider(
        "nse_announcements",
        make_http(router(), "nse"),
        source_name="NSE",
        exchange=Exchange.NSE,
        exchange_feed_url=NSE_FEED,
    )
    assert nse.not_applicable_reason(INFY_NYSE) is not None
    result = await nse.fetch(INFY_NSE, START, END, TERMS)
    assert len(result.items) == 2  # the September item is outside the window
    assert all(
        i.source_type == "official_announcement" and not i.company_filtered for i in result.items
    )

    ir = RssFeedProvider(
        "investor_relations_rss",
        make_http(router(), "ir"),
        source_name="Investor relations",
        company_feeds={"NSE:INFY": "https://ir.example.test/feed.atom"},
    )
    assert ir.not_applicable_reason(INFY_NYSE) is not None
    items = (await ir.fetch(INFY_NSE, START, END, TERMS)).items
    assert len(items) == 1 and items[0].company_filtered


async def test_yfinance_news_shape_and_window() -> None:
    items = parse_yfinance_news(fixture_json("yfinance_news.json"))
    assert items[0].url == "https://finance.example.test/infosys-retailer?.tsrc=rss"
    assert items[0].source_name == "Example Yahoo Partner" and items[0].company_filtered
    result = await YFinanceNewsProvider(loader=lambda ps: fixture_json("yfinance_news.json")).fetch(
        INFY_NSE, START, END, TERMS
    )
    assert [i.headline for i in result.items] == ["Infosys extends partnership with retailer"]

    def boom(ps: str) -> list[dict[str, object]]:
        raise RuntimeError("blocked")

    with pytest.raises(ProviderUnavailableError):
        await YFinanceNewsProvider(loader=boom).fetch(INFY_NSE, START, END, TERMS)
