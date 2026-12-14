"""Prices / profile / financials endpoints and caching, with a fake provider serving the
SYNTHETIC fixtures (no network)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data import DataFetchLog, FinancialStatementRow, PriceBar
from app.models.security import Security
from app.providers.base import CompanyProfile, ProviderUnavailableError
from app.providers.registry import ProviderRegistry
from app.services import prices as price_service
from tests.fake_providers import FakeProvider, price_frame_from_fixture
from tests.helpers import assert_error, auth_header, register_and_login

pytestmark = pytest.mark.usefixtures("listings")

INFY = "/api/v1/securities/NSE/INFY"
AAPL = "/api/v1/securities/NASDAQ/AAPL"


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(prices=price_frame_from_fixture("clean.csv"))


@pytest.fixture
def provider_registry(fake: FakeProvider) -> ProviderRegistry:
    return ProviderRegistry([fake])


@pytest.fixture
async def headers(client: AsyncClient) -> dict[str, str]:
    return auth_header(await register_and_login(client))


async def _security(db: AsyncSession, symbol: str, exchange: str) -> Security:
    return (
        await db.execute(
            select(Security).where(Security.symbol == symbol, Security.exchange == exchange)
        )
    ).scalar_one()


# ------------------------------------------------------------------ prices


async def test_prices_fetch_validate_store_and_serve(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider, db_session: AsyncSession
) -> None:
    resp = await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["served_from"] == "provider"
    assert body["currency"] == "INR"
    assert body["price_basis"] == "raw"
    assert len(body["bars"]) == 10
    first = body["bars"][0]
    assert first == {
        "date": "2026-01-05",
        "open": 100.0,
        "high": 102.0,
        "low": 99.0,
        "close": 101.0,
        "adj_close": None,
        "volume": 1000,
        "flags": [],
    }
    assert body["validation"]["quality_score"] == 100
    assert body["validation"]["is_usable"]["usable"] is True
    # clean.csv ends 104.0 (Jan 15) -> 104.5 (Jan 16)
    assert body["summary"] == {
        "last_close": 104.5,
        "last_close_date": "2026-01-16",
        "previous_close": 104.0,
        "previous_close_date": "2026-01-15",
        "change": 0.5,
        "change_pct": pytest.approx(0.4808, abs=1e-4),
        "reason": None,
    }
    assert body["provenance"]["source"] == "fixture"
    assert body["freshness"]["last_trade_date"] == "2026-01-16"

    # Stored with provenance and logged.
    bars = (await db_session.execute(select(PriceBar))).scalars().all()
    assert len(bars) == 10 and all(b.currency == "INR" and b.source == "fixture" for b in bars)
    [log] = (await db_session.execute(select(DataFetchLog))).scalars().all()
    assert (log.dataset, log.status, log.row_count) == ("prices", "success", 10)
    assert log.validation is not None and log.validation["quality_score"] == 100
    assert log.request_params["price_basis"] == "raw"


async def test_retrieved_at_is_separate_from_trade_dates(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    body = (await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)).json()
    retrieved = datetime.fromisoformat(body["provenance"]["retrieved_at"])
    assert retrieved.tzinfo is not None  # timezone-aware UTC timestamp
    trade_dates = {b["date"] for b in body["bars"]}
    assert body["provenance"]["retrieved_at"] not in trade_dates
    for bar in (await db_session.execute(select(PriceBar))).scalars():
        assert isinstance(bar.trade_date, date) and not isinstance(bar.trade_date, datetime)
        assert isinstance(bar.retrieved_at, datetime) and bar.retrieved_at.tzinfo is not None
        assert bar.retrieved_at.date() != bar.trade_date  # fixture trade dates are in the past


async def test_second_call_is_served_from_cache_and_refresh_refetches(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)
    again = (await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)).json()
    assert again["served_from"] == "cache" and len(again["bars"]) == 10
    assert fake.calls["prices"] == 1
    # A longer period than was fetched is not covered by the cache.
    await client.get(f"{INFY}/prices", params={"period": "3Y"}, headers=headers)
    assert fake.calls["prices"] == 2
    refreshed = (
        await client.get(
            f"{INFY}/prices", params={"period": "1Y", "refresh": "true"}, headers=headers
        )
    ).json()
    assert refreshed["served_from"] == "provider" and fake.calls["prices"] == 3


async def test_us_listing_is_usd(client: AsyncClient, headers: dict[str, str]) -> None:
    body = (await client.get(f"{AAPL}/prices", params={"period": "1Y"}, headers=headers)).json()
    assert body["currency"] == "USD" and body["security"]["exchange"] == "NASDAQ"


async def test_currency_mismatch_from_provider_is_refused(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.price_currency = "USD"  # provider claims USD for an NSE listing
    resp = await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)
    assert_error(resp, 503, "PROVIDER_UNAVAILABLE")


async def test_validation_flags_reach_the_response(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.prices = price_frame_from_fixture("missing_values.csv")
    body = (await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)).json()
    bars = {b["date"]: b for b in body["bars"]}
    assert bars["2026-01-06"]["close"] is None
    assert "missing_close" in bars["2026-01-06"]["flags"]
    # Summary skips nothing here: the last two closes (Jan 8, Jan 9) are valid.
    assert body["summary"]["previous_close_date"] == "2026-01-08"
    assert body["validation"]["missing"]["close"] == ["2026-01-06"]


async def test_no_price_data_is_200_with_reason(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.prices = None
    body = (await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)).json()
    assert body["bars"] == [] and body["served_from"] == "none"
    assert body["summary"]["last_close"] is None
    assert body["summary"]["reason"] == "no valid close in range"
    assert body["validation"]["is_usable"] == {
        "usable": False,
        "reason": "provider returned no price history",
    }


async def test_provider_down_without_stored_data_is_503(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider, db_session: AsyncSession
) -> None:
    fake.prices = ProviderUnavailableError("fixture", "HTTP 503")
    resp = await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)
    assert_error(resp, 503, "PROVIDER_UNAVAILABLE")
    [log] = (await db_session.execute(select(DataFetchLog))).scalars().all()
    assert log.status == "error" and log.error == "fixture: HTTP 503"


async def test_provider_down_with_stored_data_serves_stale(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)
    fake.prices = ProviderUnavailableError("fixture", "timeout")
    body = (
        await client.get(
            f"{INFY}/prices", params={"period": "1Y", "refresh": "true"}, headers=headers
        )
    ).json()
    assert body["served_from"] == "stale_cache" and body["freshness"]["is_stale"] is True
    assert len(body["bars"]) == 10 and body["notes"]


async def test_period_defaults_to_preference(client: AsyncClient, headers: dict[str, str]) -> None:
    await client.put(
        "/api/v1/preferences",
        json={"preferred_markets": ["NSE"], "analysis_period": "3Y"},
        headers=headers,
    )
    body = (await client.get(f"{INFY}/prices", headers=headers)).json()
    assert body["period"] == "3Y"


async def test_prices_require_auth_and_known_security(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    assert_error(await client.get(f"{INFY}/prices"), 401, "UNAUTHORIZED")
    assert_error(
        await client.get("/api/v1/securities/NSE/NOPE/prices", headers=headers),
        404,
        "SECURITY_NOT_FOUND",
    )
    assert_error(
        await client.get(f"{INFY}/prices", params={"period": "2Y"}, headers=headers),
        422,
        "VALIDATION_ERROR",
    )


async def test_cache_goes_stale_after_next_market_close(
    db_session: AsyncSession, fake: FakeProvider, provider_registry: ProviderRegistry
) -> None:
    security = await _security(db_session, "INFY", "NSE")
    # Retrieved Tue 2026-01-20 09:00 IST (before the 15:30 IST close = 10:00 UTC).
    fake.retrieved_at = datetime(2026, 1, 20, 3, 30, tzinfo=UTC)
    before_close = datetime(2026, 1, 20, 4, 0, tzinfo=UTC)
    r1 = await price_service.get_prices(
        db_session, provider_registry, security, period="1M", now=before_close
    )
    assert r1.served_from == "provider" and not r1.freshness.is_stale
    r2 = await price_service.get_prices(
        db_session,
        provider_registry,
        security,
        period="1M",
        now=datetime(2026, 1, 20, 9, 59, tzinfo=UTC),
    )
    assert r2.served_from == "cache" and fake.calls["prices"] == 1
    r3 = await price_service.get_prices(
        db_session,
        provider_registry,
        security,
        period="1M",
        now=datetime(2026, 1, 20, 10, 0, tzinfo=UTC),
    )
    assert r3.served_from == "provider" and fake.calls["prices"] == 2


# ------------------------------------------------------------------ profile


PROFILE = CompanyProfile(
    name="Infosys Limited",
    sector="Technology",
    industry="IT Services",
    country="India",
    website="https://example.test",
    description=None,
    employees=None,
    market_cap=1000.0,
    shares_outstanding=10.0,
    currency="INR",
)


async def test_profile_fetch_cache_and_nulls(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.profile = PROFILE
    body = (await client.get(f"{INFY}/profile", headers=headers)).json()
    assert body["available"] is True and body["served_from"] == "provider"
    assert body["profile"]["market_cap"] == 1000.0 and body["profile"]["currency"] == "INR"
    assert set(body["unavailable_fields"]) == {"description", "employees"}
    assert body["provenance"]["source"] == "fixture"
    cached = (await client.get(f"{INFY}/profile", headers=headers)).json()
    assert cached["served_from"] == "cache" and fake.calls["profile"] == 1


async def test_profile_market_cap_in_other_currency_is_dropped(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.profile = CompanyProfile(name="X", market_cap=5.0, currency="USD")
    body = (await client.get(f"{INFY}/profile", headers=headers)).json()
    assert body["profile"]["market_cap"] is None and "market_cap" in body["unavailable_fields"]


async def test_profile_unavailable_handling(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    body = (await client.get(f"{INFY}/profile", headers=headers)).json()  # provider: no data
    assert body == {
        **body,
        "available": False,
        "reason": "provider returned no company profile",
        "profile": None,
    }
    fake.profile = ProviderUnavailableError("fixture", "HTTP 500")
    assert_error(
        await client.get(f"{INFY}/profile", params={"refresh": "true"}, headers=headers),
        503,
        "PROVIDER_UNAVAILABLE",
    )


# ------------------------------------------------------------------ financials


def _frame(rows: dict[str, list[float]], periods: list[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=periods).T


BALANCE = _frame(  # SYNTHETIC: yfinance-style labels, made-up numbers
    {
        "Total Assets": [1000.0, 900.0],
        "Total Liabilities Net Minority Interest": [600.0, 500.0],
        "Total Equity Gross Minority Interest": [400.0, 250.0],  # 2024: off by 16.7%
        "Cash And Cash Equivalents": [100.0, float("nan")],
    },
    ["2025-03-31", "2024-03-31"],
)
CASHFLOW = _frame({"Operating Cash Flow": [800.0], "Capital Expenditure": [-200.0]}, ["2025-03-31"])


async def test_financials_balance_sheet(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider, db_session: AsyncSession
) -> None:
    fake.name = "yfinance"  # use yfinance's label vocabulary
    fake.statements[("balance", "annual")] = BALANCE
    resp = await client.get(f"{INFY}/financials", params={"statement": "balance"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body: dict[str, Any] = resp.json()
    assert body["available"] is True
    assert body["currency"] == "INR" and body["reported_currency"] == "INR"
    assert (body["unit"], body["scale"]) == ("absolute", 1)
    latest, older = body["periods"]
    assert latest["fiscal_period_end"] == "2025-03-31"
    assert latest["items"]["total_assets"] == 1000.0
    assert latest["items"]["inventory"] is None and "inventory" in latest["unavailable_items"]
    assert older["items"]["cash_and_equivalents"] is None  # NaN preserved as null
    assert "balance_identity_mismatch" in older["validation_flags"]
    assert "balance_identity_mismatch" not in latest["validation_flags"]
    assert "inventory" in body["unavailable_items"]  # missing in every period
    assert body["provenance"]["source"] == "yfinance"

    rows = (await db_session.execute(select(FinancialStatementRow))).scalars().all()
    assert len(rows) == 2 and all(r.statement_type == "balance" for r in rows)

    again = (
        await client.get(f"{INFY}/financials", params={"statement": "balance"}, headers=headers)
    ).json()
    assert again["served_from"] == "cache" and fake.calls["balance:annual"] == 1


async def test_financials_derived_free_cash_flow(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.name = "yfinance"
    fake.statements[("cashflow", "annual")] = CASHFLOW
    body = (
        await client.get(f"{INFY}/financials", params={"statement": "cashflow"}, headers=headers)
    ).json()
    [p] = body["periods"]
    assert p["items"]["free_cash_flow"] == 600.0
    assert p["derived_items"]["free_cash_flow"]["derived"] is True
    assert "OCF" in p["derived_items"]["free_cash_flow"]["formula"]


async def test_financials_unavailable_is_not_an_error(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    resp = await client.get(
        f"{INFY}/financials",
        params={"statement": "balance", "period": "quarterly"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is False
    assert body["reason"] == "provider returned no balance sheet"
    assert body["periods"] == [] and body["served_from"] == "none"


async def test_financials_reported_currency_differs(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.name = "yfinance"
    fake.statement_currency = "USD"
    fake.statements[("cashflow", "annual")] = CASHFLOW
    body = (
        await client.get(f"{INFY}/financials", params={"statement": "cashflow"}, headers=headers)
    ).json()
    assert body["currency"] == "INR" and body["reported_currency"] == "USD"
    assert "reported_currency_differs_from_trading_currency" in body["validation_flags"]
    assert any("Do not combine" in n for n in body["notes"])


async def test_financials_provider_down(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.statements[("income", "annual")] = ProviderUnavailableError("fixture", "timeout")
    assert_error(
        await client.get(f"{INFY}/financials", headers=headers), 503, "PROVIDER_UNAVAILABLE"
    )
    assert_error(
        await client.get(f"{INFY}/financials", params={"statement": "equity"}, headers=headers),
        422,
        "VALIDATION_ERROR",
    )


async def test_newer_incomplete_row_does_not_overwrite_valid_close(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider, db_session: AsyncSession
) -> None:
    # First fetch stores Jan 16 with close 104.5.
    await client.get(f"{INFY}/prices", params={"period": "1Y"}, headers=headers)
    # A later fetch returns the same session without a close (seen live from the provider).
    frame = price_frame_from_fixture("clean.csv")
    frame.loc[frame.index[-1], "close"] = float("nan")
    fake.prices = frame
    body = (
        await client.get(
            f"{INFY}/prices", params={"period": "1Y", "refresh": "true"}, headers=headers
        )
    ).json()
    last = body["bars"][-1]
    assert last["date"] == "2026-01-16" and last["close"] == 104.5 and last["flags"] == []
    assert body["summary"]["last_close_date"] == "2026-01-16"
    stored = (
        await db_session.execute(select(PriceBar).where(PriceBar.trade_date == date(2026, 1, 16)))
    ).scalar_one()
    assert float(stored.close or 0) == 104.5
