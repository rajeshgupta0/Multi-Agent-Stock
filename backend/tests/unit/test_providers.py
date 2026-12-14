"""Symbol mapping, response mapping, HTTP layer (retries/caching/secrets) and registry fallback.
The HTTP layer is mocked with httpx.MockTransport; the data shapes are the providers' own."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from app.core.markets import Exchange
from app.providers.base import (
    Capability,
    MarketDataProvider,
    ProvenanceMeta,
    ProviderNoDataError,
    ProviderResult,
    ProviderUnavailableError,
    SecurityMatch,
)
from app.providers.fmp_provider import match_from_fmp
from app.providers.http import public_url
from app.providers.registry import ProviderRegistry
from app.providers.sec_edgar_provider import parse_ticker_table
from app.providers.yfinance_provider import (
    from_provider_symbol,
    match_from_yahoo_quote,
    to_provider_symbol,
)
from app.services.search_service import normalise_query
from tests.provider_helpers import make_fmp_registry, make_http

# ------------------------------------------------------------------ symbol mapping


@pytest.mark.parametrize(
    ("symbol", "exchange", "expected"),
    [
        ("INFY", Exchange.NSE, "INFY.NS"),
        ("infy", Exchange.BSE, "INFY.BO"),
        ("INFY", Exchange.NYSE, "INFY"),
        ("AAPL", Exchange.NASDAQ, "AAPL"),
        ("BRK.B", Exchange.NYSE, "BRK-B"),
    ],
)
def test_to_provider_symbol(symbol: str, exchange: Exchange, expected: str) -> None:
    assert to_provider_symbol(symbol, exchange) == expected


@pytest.mark.parametrize(
    ("provider_symbol", "expected"),
    [("INFY.NS", "INFY"), ("reliance.bo", "RELIANCE"), ("AAPL", "AAPL")],
)
def test_from_provider_symbol(provider_symbol: str, expected: str) -> None:
    assert from_provider_symbol(provider_symbol) == expected


@pytest.mark.parametrize(
    ("raw", "text", "ticker", "implied"),
    [
        ("  Infosys  ", "Infosys", "INFOSYS", None),
        ("infy.ns", "infy", "INFY", Exchange.NSE),
        ("RELIANCE.BO", "RELIANCE", "RELIANCE", Exchange.BSE),
        ("Tata   Consultancy", "Tata Consultancy", "TATA CONSULTANCY", None),
        (".NS", ".NS", ".NS", None),
    ],
)
def test_normalise_query(raw: str, text: str, ticker: str, implied: Exchange | None) -> None:
    q = normalise_query(raw)
    assert (q.text, q.ticker, q.implied_exchange) == (text, ticker, implied)


def test_yahoo_quote_mapping() -> None:
    nse = match_from_yahoo_quote(
        {
            "symbol": "INFY.NS",
            "exchange": "NSI",
            "quoteType": "EQUITY",
            "longname": "Infosys Limited",
        }
    )
    assert nse is not None
    assert (nse.symbol, nse.exchange, nse.currency, nse.provider_symbol) == (
        "INFY",
        Exchange.NSE,
        "INR",
        "INFY.NS",
    )
    adr = match_from_yahoo_quote(
        {"symbol": "INFY", "exchange": "NYQ", "quoteType": "EQUITY", "shortname": "Infosys Limited"}
    )
    assert adr is not None and adr.exchange == Exchange.NYSE and adr.currency == "USD"
    # Unsupported exchange or non-equity -> dropped, never guessed.
    assert (
        match_from_yahoo_quote(
            {"symbol": "INFY.F", "exchange": "FRA", "quoteType": "EQUITY", "longname": "x"}
        )
        is None
    )
    assert (
        match_from_yahoo_quote(
            {"symbol": "^NSEI", "exchange": "NSI", "quoteType": "INDEX", "longname": "x"}
        )
        is None
    )


def test_fmp_mapping() -> None:
    m = match_from_fmp({"symbol": "TCS.NS", "name": "Tata Consultancy Services", "exchange": "NSE"})
    assert m is not None and (m.symbol, m.exchange, m.provider_symbol) == (
        "TCS",
        Exchange.NSE,
        "TCS.NS",
    )
    assert match_from_fmp({"symbol": "X", "name": "Y", "exchange": "LSE"}) is None


def test_sec_ticker_table_parsing() -> None:
    payload = {
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [[320193, "Apple Inc.", "AAPL", "Nasdaq"], [1, "OTC Co", "OTCX", "OTC"]],
    }
    assert parse_ticker_table(payload) == [(320193, "Apple Inc.", "AAPL", Exchange.NASDAQ)]


# ------------------------------------------------------------------ HTTP layer


def test_public_url_strips_api_key() -> None:
    url = public_url("https://x.test/a", {"query": "INFY", "apikey": "SECRET"})
    assert "SECRET" not in url and "apikey" not in url and "query=INFY" in url


async def test_retries_on_5xx_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else httpx.Response(200, json={"ok": 1})

    assert await make_http(handler).get_json("https://x.test/a") == {"ok": 1}
    assert calls["n"] == 3


async def test_429_exhausts_retries_and_raises_unavailable() -> None:
    calls = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429)

    with pytest.raises(ProviderUnavailableError, match="HTTP 429"):
        await make_http(handler, attempts=3).get_json("https://x.test/a")
    assert calls["n"] == 3


async def test_timeout_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderUnavailableError, match="timeout"):
        await make_http(handler).get_json("https://x.test/a")


async def test_404_is_no_data_and_401_is_not_retried() -> None:
    with pytest.raises(ProviderNoDataError):
        await make_http(lambda _: httpx.Response(404)).get_json("https://x.test/a")

    calls = {"n": 0}

    def unauthorized(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401)

    with pytest.raises(ProviderUnavailableError, match="401"):
        await make_http(unauthorized).get_json("https://x.test/a")
    assert calls["n"] == 1


async def test_responses_are_cached() -> None:
    calls = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=[1, 2])

    http = make_http(handler, ttl_seconds=60)
    assert await http.get_json("https://x.test/a", params={"q": "x"}) == [1, 2]
    assert await http.get_json("https://x.test/a", params={"q": "x"}) == [1, 2]
    assert calls["n"] == 1


# ------------------------------------------------------------------ registry


class _Fake(MarketDataProvider):
    capabilities = frozenset({Capability.SEARCH})
    exchanges = frozenset(Exchange)

    def __init__(self, name: str, outcome: list[SecurityMatch] | Exception) -> None:
        self.name = name
        self.outcome = outcome
        self.calls = 0

    async def search(
        self, query: str, exchanges: frozenset[Exchange]
    ) -> ProviderResult[list[SecurityMatch]]:
        self.calls += 1
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return ProviderResult(
            self.outcome, ProvenanceMeta(source=self.name, retrieved_at=datetime.now(UTC))
        )


_MATCH = SecurityMatch("AAPL", "Apple Inc.", Exchange.NASDAQ, "USD", "AAPL")


async def test_registry_falls_back_in_order() -> None:
    down = _Fake("fmp", ProviderUnavailableError("fmp", "HTTP 503"))
    empty = _Fake("yfinance", [])
    good = _Fake("sec_edgar", [_MATCH])
    result = await ProviderRegistry([good, empty, down]).search("apple", frozenset(Exchange))
    assert result.provenance.source == "sec_edgar"
    assert (down.calls, empty.calls, good.calls) == (1, 1, 1)


async def test_registry_all_down_raises_unavailable() -> None:
    providers = [
        _Fake("fmp", ProviderUnavailableError("fmp", "x")),
        _Fake("yfinance", ProviderUnavailableError("yfinance", "y")),
    ]
    with pytest.raises(ProviderUnavailableError):
        await ProviderRegistry(providers).search("apple", frozenset(Exchange))


async def test_registry_all_empty_returns_empty() -> None:
    result = await ProviderRegistry([_Fake("yfinance", [])]).search("zzz", frozenset(Exchange))
    assert result.data == []


async def test_fmp_search_over_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["apikey"] == "test-key"
        if request.url.path.endswith("search-symbol"):
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "MSFT",
                        "name": "Microsoft Corporation",
                        "exchange": "NASDAQ",
                        "currency": "USD",
                    }
                ],
            )
        return httpx.Response(200, json=[])

    result = await make_fmp_registry(handler).search("MSFT", frozenset({Exchange.NASDAQ}))
    assert [(m.symbol, m.exchange) for m in result.data] == [("MSFT", Exchange.NASDAQ)]
    assert result.provenance.source_url and "test-key" not in result.provenance.source_url
