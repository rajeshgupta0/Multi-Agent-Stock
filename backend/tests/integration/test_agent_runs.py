"""POST /agents/fundamental/run and /agents/technical/run, with the fake provider serving
SYNTHETIC fixtures (no network)."""

from __future__ import annotations

import pandas as pd
import pytest
from httpx import AsyncClient

from app.providers.base import CompanyProfile, ProviderUnavailableError
from app.providers.registry import ProviderRegistry
from tests.fake_providers import FakeProvider, price_frame_from_fixture
from tests.helpers import assert_error, auth_header, register_and_login

pytestmark = pytest.mark.usefixtures("listings")


def _frame(rows: dict[str, list[float]], periods: list[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=periods).T


YEARS = ["2025-03-31", "2024-03-31", "2023-03-31"]
INCOME = _frame(  # yfinance labels, synthetic numbers
    {
        "Total Revenue": [1200.0, 1000.0, 900.0],
        "Gross Profit": [500.0, 400.0, 340.0],
        "Operating Income": [240.0, 200.0, 170.0],
        "Interest Expense": [20.0, 25.0, 25.0],
        "Net Income": [150.0, 130.0, 120.0],
        "Diluted EPS": [15.0, 13.0, 12.0],
    },
    YEARS,
)
BALANCE = _frame(
    {
        "Total Assets": [2000.0, 1800.0, 1700.0],
        "Total Liabilities Net Minority Interest": [1100.0, 1000.0, 950.0],
        "Total Equity Gross Minority Interest": [900.0, 800.0, 750.0],
        "Total Debt": [450.0, 420.0, 400.0],
    },
    YEARS,
)


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(
        "yfinance",
        prices=price_frame_from_fixture("clean.csv"),
        profile=CompanyProfile(
            name="Infosys Limited", industry="IT Services", shares_outstanding=10.0, currency="INR"
        ),
        statements={("income", "annual"): INCOME, ("balance", "annual"): BALANCE},
    )


@pytest.fixture
def provider_registry(fake: FakeProvider) -> ProviderRegistry:
    return ProviderRegistry([fake])


@pytest.fixture
async def headers(client: AsyncClient) -> dict[str, str]:
    return auth_header(await register_and_login(client))


async def test_fundamental_run(client: AsyncClient, headers: dict[str, str]) -> None:
    resp = await client.post(
        "/api/v1/agents/fundamental/run",
        json={"exchange": "NSE", "symbol": "INFY", "period": "1Y"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_name"] == "fundamental" and body["status"] == "partial"
    m = {x["name"]: x for x in body["metrics"]}
    assert m["net_margin"]["value"] == pytest.approx(12.5)
    assert m["roe"]["value"] == pytest.approx(17.647059, abs=1e-6)
    # Latest price from clean.csv is 104.5; EPS 15 (annual: no quarterly data) -> P/E 6.966667
    assert m["pe_ratio"]["value"] == pytest.approx(104.5 / 15, abs=1e-6)
    assert "TTM not available" in m["pe_ratio"]["period"]
    assert m["market_cap"]["value"] == pytest.approx(1045.0)  # 104.5 x 10
    gaps = {g["field"] for g in body["data_gaps"]}
    assert {"cashflow_annual", "income_quarterly"} <= gaps
    assert body["llm_used"] is False and body["summary_text"]
    assert body["currency_check"]["consistent"] is True
    assert {p["source"] for p in body["provenance"]} == {"yfinance"}


async def test_fundamental_run_unknown_security(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    resp = await client.post(
        "/api/v1/agents/fundamental/run",
        json={"exchange": "NSE", "symbol": "NOPE"},
        headers=headers,
    )
    assert_error(resp, 404, "SECURITY_NOT_FOUND")


async def test_fundamental_run_survives_provider_outage(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.prices = ProviderUnavailableError("yfinance", "down")
    fake.profile = ProviderUnavailableError("yfinance", "down")
    fake.statements = {
        k: ProviderUnavailableError("yfinance", "down") for k in [("income", "annual")]
    }
    resp = await client.post(
        "/api/v1/agents/fundamental/run",
        json={"exchange": "NSE", "symbol": "INFY"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "partial"
    assert any(g["field"] == "latest_price" for g in body["data_gaps"])


async def test_technical_run(client: AsyncClient, headers: dict[str, str]) -> None:
    resp = await client.post(
        "/api/v1/agents/technical/run",
        json={
            "exchange": "NSE",
            "symbol": "INFY",
            "period": "1Y",
            "config": {"sma_periods": [5, 20]},
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_name"] == "technical"
    m = {x["name"]: x for x in body["metrics"]}
    # clean.csv has 10 closes: SMA5 ok, SMA20 insufficient.
    assert m["sma_5"]["value"] == pytest.approx((101.0 + 102.0 + 102.5 + 104.0 + 104.5) / 5)
    assert (
        m["sma_20"]["status"] == "insufficient_data"
        and m["sma_20"]["reason"] == "needs 20 valid closes, has 10"
    )
    assert body["chart_data"]["dates"][0] == "2026-01-05"
    assert body["config"]["sma_periods"] == [5, 20]
    assert body["summary_text"].endswith("not predictions.")


async def test_technical_config_validation(client: AsyncClient, headers: dict[str, str]) -> None:
    resp = await client.post(
        "/api/v1/agents/technical/run",
        json={"exchange": "NSE", "symbol": "INFY", "config": {"rsi_period": 500}},
        headers=headers,
    )
    assert_error(resp, 422, "VALIDATION_ERROR")


async def test_runs_require_auth(client: AsyncClient) -> None:
    for path in ("/api/v1/agents/fundamental/run", "/api/v1/agents/technical/run"):
        assert_error(
            await client.post(path, json={"exchange": "NSE", "symbol": "INFY"}), 401, "UNAUTHORIZED"
        )
