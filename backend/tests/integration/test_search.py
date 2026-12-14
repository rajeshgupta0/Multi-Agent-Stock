"""Company search over the labelled listing fixtures (+ mocked provider HTTP)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from tests.helpers import assert_error, auth_header, register_and_login
from tests.provider_helpers import Handler

SEARCH = "/api/v1/securities/search"
ALL = "NSE,BSE,NYSE,NASDAQ"

pytestmark = pytest.mark.usefixtures("listings")


async def _search(client: AsyncClient, token: str, q: str, exchanges: str | None = ALL) -> Any:
    params = {"q": q} | ({"exchanges": exchanges} if exchanges else {})
    resp = await client.get(SEARCH, params=params, headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
async def token(client: AsyncClient) -> str:
    return await register_and_login(client)


async def test_infosys_by_name_returns_each_listing_separately(
    client: AsyncClient, token: str
) -> None:
    body = await _search(client, token, "Infosys")
    rows = {(r["symbol"], r["exchange"]): r for r in body["results"]}
    assert ("INFY", "NSE") in rows and ("INFY", "BSE") in rows and ("INFY", "NYSE") in rows
    assert rows[("INFY", "NSE")]["currency"] == "INR"
    assert rows[("INFY", "BSE")]["currency"] == "INR"
    assert rows[("INFY", "NYSE")]["currency"] == "USD"
    assert all(r["match_type"] == "name_prefix" for r in rows.values())
    assert body["query"] == "Infosys" and body["took_ms"] >= 0 and body["message"] is None


async def test_reliance_exact_ticker_first(client: AsyncClient, token: str) -> None:
    body = await _search(client, token, "RELIANCE")
    first = body["results"][0]
    assert first["symbol"] == "RELIANCE" and first["match_type"] == "exact_symbol"


async def test_tata_consultancy_finds_tcs(client: AsyncClient, token: str) -> None:
    body = await _search(client, token, "Tata Consultancy")
    assert {r["symbol"] for r in body["results"]} == {"TCS"}


async def test_aapl_and_microsoft(client: AsyncClient, token: str) -> None:
    aapl = await _search(client, token, "aapl")
    assert aapl["results"][0]["symbol"] == "AAPL"
    assert aapl["results"][0]["exchange"] == "NASDAQ"
    msft = await _search(client, token, "Microsoft")
    assert msft["results"][0]["symbol"] == "MSFT"
    assert msft["results"][0]["name"] == "Microsoft Corporation"


async def test_ranking_exact_then_prefix_then_name(client: AsyncClient, token: str) -> None:
    # "AAP": AAPL and AAPG are ticker prefixes; shorter/alphabetical tie-break is stable.
    body = await _search(client, token, "AAP", "NASDAQ")
    assert [r["match_type"] for r in body["results"]] == ["symbol_prefix", "symbol_prefix"]
    # "INFY": exact ticker rows come before anything matched by name.
    body = await _search(client, token, "INFY")
    types = [r["match_type"] for r in body["results"]]
    assert types[:3] == ["exact_symbol"] * 3
    assert types == sorted(
        types, key=["exact_symbol", "symbol_prefix", "name_prefix", "fuzzy_name"].index
    )


async def test_fuzzy_name_match(client: AsyncClient, token: str) -> None:
    body = await _search(client, token, "Infosis")  # misspelt
    assert any(r["symbol"] == "INFY" and r["match_type"] == "fuzzy_name" for r in body["results"])


async def test_suffix_is_stripped_and_selects_exchange(client: AsyncClient, token: str) -> None:
    body = await _search(client, token, "infy.ns")
    assert [(r["symbol"], r["exchange"]) for r in body["results"]] == [("INFY", "NSE")]


async def test_defaults_to_preferred_markets(client: AsyncClient, token: str) -> None:
    body = await _search(client, token, "Infosys", exchanges=None)  # defaults: NSE, BSE
    assert {r["exchange"] for r in body["results"]} == {"NSE", "BSE"}


async def test_empty_query_is_422(client: AsyncClient, token: str) -> None:
    assert_error(
        await client.get(SEARCH, params={"q": ""}, headers=auth_header(token)),
        422,
        "VALIDATION_ERROR",
    )
    assert_error(
        await client.get(SEARCH, params={"q": "   "}, headers=auth_header(token)),
        422,
        "VALIDATION_ERROR",
    )


async def test_unknown_exchange_is_422(client: AsyncClient, token: str) -> None:
    resp = await client.get(
        SEARCH, params={"q": "x", "exchanges": "LSE"}, headers=auth_header(token)
    )
    assert_error(resp, 422, "VALIDATION_ERROR")


async def test_invalid_ticker_returns_empty_with_message(client: AsyncClient, token: str) -> None:
    body = await _search(client, token, "QQZZXX")
    assert body["results"] == []
    assert body["message"] == (
        "No company found for 'QQZZXX'. Check the spelling or try the ticker symbol."
    )


async def test_search_requires_auth(client: AsyncClient) -> None:
    assert_error(await client.get(SEARCH, params={"q": "INFY"}), 401, "UNAUTHORIZED")


async def test_security_details(client: AsyncClient, token: str) -> None:
    resp = await client.get("/api/v1/securities/nse/infy", headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    sec = resp.json()
    assert sec["symbol"] == "INFY" and sec["exchange"] == "NSE"
    assert sec["provider_symbol"] == "INFY.NS"
    assert sec["currency"] == "INR" and sec["isin"] == "INE009A01021"
    assert sec["source"] == "nse_equity_list" and sec["retrieved_at"]
    assert_error(
        await client.get("/api/v1/securities/NSE/NOPE123", headers=auth_header(token)),
        404,
        "SECURITY_NOT_FOUND",
    )


# ------------------------------------------------------------------ provider fallback


class TestProviderDown:
    @pytest.fixture
    def provider_handler(self) -> Handler:
        return lambda request: httpx.Response(503)

    async def test_provider_failure_is_503(self, client: AsyncClient, token: str) -> None:
        resp = await client.get(
            SEARCH, params={"q": "QQZZXX", "exchanges": ALL}, headers=auth_header(token)
        )
        assert_error(resp, 503, "PROVIDER_UNAVAILABLE")

    async def test_local_hit_does_not_need_provider(self, client: AsyncClient, token: str) -> None:
        body = await _search(client, token, "INFY")
        assert body["results"]


class TestProviderFallback:
    @pytest.fixture
    def provider_handler(self) -> Handler:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("search-name"):
                return httpx.Response(
                    200,
                    json=[{"symbol": "NVDA", "name": "NVIDIA Corporation", "exchange": "NASDAQ"}],
                )
            return httpx.Response(200, json=[])

        return handler

    async def test_provider_result_is_stored_and_returned(
        self, client: AsyncClient, token: str
    ) -> None:
        body = await _search(client, token, "NVIDIA", "NASDAQ")
        [row] = body["results"]
        assert row["symbol"] == "NVDA" and row["match_type"] == "provider"
        assert row["source"] == "fmp" and row["security_id"]
        # Now in the local table:
        again = await _search(client, token, "NVDA", "NASDAQ")
        assert again["results"][0]["match_type"] == "exact_symbol"
