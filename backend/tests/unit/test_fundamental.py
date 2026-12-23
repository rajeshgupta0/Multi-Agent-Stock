"""Fundamental agent: every ratio checked against hand-computed reference values.

The statement set below is a SYNTHETIC TEST FIXTURE (round numbers, not a real company). The
arithmetic for each expected value is written next to the assertion.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import pandas as pd
import pytest

from app.agents.common.schemas import SecurityRef
from app.agents.fundamental import calculations as calc
from app.agents.fundamental.agent import FundamentalAgent
from app.agents.fundamental.analysis import build_history, direction_of
from app.agents.fundamental.schemas import (
    CompanyFundamentals,
    FundamentalInput,
    FxConversion,
    LatestPrice,
    StatementPeriodData,
    StatementSet,
)
from app.core.markets import Exchange
from app.providers.registry import ProviderRegistry
from app.services.fx import fetch_rate
from tests.fake_providers import FakeProvider

FY25, FY24, FY23 = date(2025, 3, 31), date(2024, 3, 31), date(2023, 3, 31)


def period(end: date, flags: list[str] | None = None, **items: float | None) -> StatementPeriodData:
    return StatementPeriodData(
        fiscal_period_end=end, items=dict(items), validation_flags=flags or []
    )


def fixture_company(symbol: str = "TEST", scale: float = 1.0, **overrides: Any) -> dict[str, Any]:
    s = scale
    data: dict[str, Any] = {
        "security": SecurityRef(symbol=symbol, exchange=Exchange.NSE, currency="INR"),
        "latest_price": LatestPrice(value=300.0, date=date(2025, 6, 2), currency="INR"),
        "shares_outstanding": 10.0,
        "income_annual": StatementSet(
            reported_currency="INR",
            periods=[
                period(
                    FY25,
                    total_revenue=1200 * s,
                    cost_of_revenue=700 * s,
                    gross_profit=500 * s,
                    operating_income=240 * s,
                    interest_expense=20 * s,
                    net_income=150 * s,
                    eps_diluted=15.0,
                ),
                period(
                    FY24,
                    total_revenue=1000 * s,
                    cost_of_revenue=600 * s,
                    gross_profit=400 * s,
                    operating_income=200 * s,
                    interest_expense=25 * s,
                    net_income=130 * s,
                    eps_diluted=13.0,
                ),
                period(
                    FY23,
                    total_revenue=900 * s,
                    cost_of_revenue=560 * s,
                    gross_profit=340 * s,
                    operating_income=170 * s,
                    interest_expense=25 * s,
                    net_income=120 * s,
                    eps_diluted=12.0,
                ),
            ],
        ),
        "income_quarterly": StatementSet(
            reported_currency="INR",
            periods=[
                period(date(2025, 3, 31), eps_diluted=4.0),
                period(date(2024, 12, 31), eps_diluted=3.5),
                period(date(2024, 9, 30), eps_diluted=4.2),
                period(date(2024, 6, 30), eps_diluted=3.3),
            ],
        ),
        "balance_annual": StatementSet(
            reported_currency="INR",
            periods=[
                period(
                    FY25,
                    total_assets=2000 * s,
                    total_liabilities=1100 * s,
                    total_equity=900 * s,
                    current_assets=800 * s,
                    current_liabilities=400 * s,
                    cash_and_equivalents=150 * s,
                    total_debt=450 * s,
                ),
                period(
                    FY24,
                    total_assets=1800 * s,
                    total_liabilities=1000 * s,
                    total_equity=800 * s,
                    current_assets=700 * s,
                    current_liabilities=400 * s,
                    cash_and_equivalents=120 * s,
                    total_debt=420 * s,
                ),
                period(
                    FY23,
                    total_assets=1700 * s,
                    total_liabilities=950 * s,
                    total_equity=750 * s,
                    current_assets=650 * s,
                    current_liabilities=380 * s,
                    cash_and_equivalents=100 * s,
                    total_debt=400 * s,
                ),
            ],
        ),
        "cashflow_annual": StatementSet(
            reported_currency="INR",
            periods=[
                period(
                    FY25, operating_cash_flow=210 * s, capital_expenditure=-60 * s
                ),  # FCF not reported
                period(
                    FY24,
                    operating_cash_flow=180 * s,
                    capital_expenditure=-50 * s,
                    free_cash_flow=130 * s,
                ),
            ],
        ),
    }
    data.update(overrides)
    return data


def company(**overrides: Any) -> CompanyFundamentals:
    return CompanyFundamentals(**fixture_company(**overrides))


def by_name(metrics: list[Any]) -> dict[str, Any]:
    return {m.name: m for m in metrics}


# ------------------------------------------------------------------ reference values


def test_every_ratio_matches_hand_computed_values() -> None:
    m = by_name(calc.compute_all(company()))

    def v(name: str) -> float:
        value = m[name].value
        assert value is not None, (name, m[name].reason)
        return float(value)

    assert v("revenue_growth_yoy") == pytest.approx(20.0)  # (1200 - 1000) / 1000 x 100
    assert v("revenue_cagr") == pytest.approx(
        (math.sqrt(1200 / 900) - 1) * 100
    )  # (1200/900)^(1/2) - 1 = 15.4701%
    assert v("revenue_cagr") == pytest.approx(15.470054, abs=1e-6)
    assert v("net_income_growth") == pytest.approx(15.384615, abs=1e-6)  # (150 - 130) / 130 x 100
    assert v("eps_diluted") == 15.0
    assert v("eps_diluted_growth") == pytest.approx(15.384615, abs=1e-6)  # (15 - 13) / 13 x 100
    assert v("gross_margin") == pytest.approx(41.666667, abs=1e-6)  # 500 / 1200 x 100
    assert v("operating_margin") == pytest.approx(20.0)  # 240 / 1200 x 100
    assert v("net_margin") == pytest.approx(12.5)  # 150 / 1200 x 100
    assert v("roe") == pytest.approx(17.647059, abs=1e-6)  # 150 / ((800 + 900) / 2 = 850) x 100
    assert v("roa") == pytest.approx(7.894737, abs=1e-6)  # 150 / ((1800 + 2000) / 2 = 1900) x 100
    assert v("pe_ratio") == pytest.approx(20.0)  # 300 / (4 + 3.5 + 4.2 + 3.3 = 15.0)
    assert v("pb_ratio") == pytest.approx(3.333333, abs=1e-6)  # 300 / (900 / 10 = 90)
    assert v("market_cap") == pytest.approx(3000.0)  # 300 x 10
    assert v("debt_to_equity") == pytest.approx(0.5)  # 450 / 900
    assert v("current_ratio") == pytest.approx(2.0)  # 800 / 400
    assert v("interest_coverage") == pytest.approx(12.0)  # 240 / |20|
    assert v("net_debt") == pytest.approx(300.0)  # 450 - 150
    assert v("free_cash_flow") == pytest.approx(150.0)  # 210 + (-60), derived and labelled
    assert "capital_expenditure" in m["free_cash_flow"].formula
    assert v("fcf_margin") == pytest.approx(12.5)  # 150 / 1200 x 100
    assert v("ocf_to_net_income") == pytest.approx(1.4)  # 210 / 150

    pe = m["pe_ratio"]
    assert pe.period == "TTM (sum of last 4 quarterly diluted EPS)"
    assert pe.inputs["quarterly_eps_diluted"] == [4.0, 3.5, 4.2, 3.3]
    assert m["roe"].reason is None  # opening equity available


def test_pe_falls_back_to_annual_eps_with_label() -> None:
    m = by_name(calc.compute_all(company(income_quarterly=StatementSet(available=False))))
    assert m["pe_ratio"].value == pytest.approx(20.0)  # 300 / annual EPS 15
    assert "TTM not available" in (m["pe_ratio"].period or "")


def test_roe_falls_back_to_closing_equity_with_note() -> None:
    data = fixture_company()
    data["balance_annual"] = StatementSet(
        reported_currency="INR", periods=[data["balance_annual"].periods[0]]
    )
    m = by_name(calc.compute_all(CompanyFundamentals(**data)))
    assert m["roe"].value == pytest.approx(16.666667, abs=1e-6)  # 150 / 900 x 100
    assert m["roe"].reason and "closing" in m["roe"].reason


def test_cagr_needs_three_annual_periods() -> None:
    data = fixture_company()
    data["income_annual"] = StatementSet(
        reported_currency="INR", periods=data["income_annual"].periods[:2]
    )
    m = by_name(calc.compute_all(CompanyFundamentals(**data)))
    assert m["revenue_cagr"].value is None and m["revenue_cagr"].status == "insufficient_data"
    assert m["revenue_cagr"].reason == "needs 3 annual periods with revenue, has 2"


def test_negative_eps() -> None:
    data = fixture_company()
    data["income_quarterly"] = StatementSet(
        reported_currency="INR",
        periods=[
            period(d, eps_diluted=-1.0)
            for d in (date(2025, 3, 31), date(2024, 12, 31), date(2024, 9, 30), date(2024, 6, 30))
        ],
    )
    m = by_name(calc.compute_all(CompanyFundamentals(**data)))
    assert m["pe_ratio"].value is None
    assert m["pe_ratio"].reason == "not meaningful: negative earnings"
    assert m["pe_ratio"].inputs["eps_diluted"] == -4.0


def test_zero_equity() -> None:
    data = fixture_company()
    zero = (
        data["balance_annual"]
        .periods[0]
        .model_copy(
            update={"items": {**data["balance_annual"].periods[0].items, "total_equity": 0.0}}
        )
    )
    data["balance_annual"] = StatementSet(reported_currency="INR", periods=[zero])
    m = by_name(calc.compute_all(CompanyFundamentals(**data)))
    for name in ("roe", "pb_ratio", "debt_to_equity"):
        assert m[name].value is None, name
        assert m[name].status == "invalid_input", name
        assert "zero or negative" in (m[name].reason or ""), name


def test_currency_mismatch_marks_price_ratios_invalid() -> None:
    data = fixture_company(
        latest_price=LatestPrice(value=300.0, date=date(2025, 6, 2), currency="USD")
    )
    m = by_name(calc.compute_all(CompanyFundamentals(**data)))
    for name in ("pe_ratio", "pb_ratio"):
        assert m[name].status == "invalid_input"
        assert (
            m[name].reason
            == "price is in USD but statements are in INR; no FX conversion was supplied"
        )
    # Ratios that use statements only, or the price only, are unaffected.
    assert m["net_margin"].value == pytest.approx(12.5)
    assert m["market_cap"].value == pytest.approx(3000.0) and m["market_cap"].unit == "USD"


def test_documented_fx_conversion_is_applied() -> None:
    data = CompanyFundamentals(
        **fixture_company(
            latest_price=LatestPrice(value=300.0, date=date(2025, 6, 2), currency="USD")
        )
    )
    fx = FxConversion(
        from_currency="INR", to_currency="USD", rate=0.012, source="test", as_of=date(2025, 6, 2)
    )
    m = by_name(calc.compute_all(data, fx))
    assert m["pe_ratio"].value == pytest.approx(1666.666667, abs=1e-6)  # 300 / (15 x 0.012 = 0.18)
    assert m["pe_ratio"].inputs["fx_rate"] == 0.012
    assert m["pb_ratio"].value == pytest.approx(277.777778, abs=1e-6)  # 300 / (90 x 0.012 = 1.08)


# ------------------------------------------------------------------ history & direction


def test_direction_band() -> None:
    assert direction_of(2.0, True) == "stable"  # within ±2%
    assert direction_of(2.5, True) == "improving"
    assert direction_of(-2.5, True) == "declining"
    assert direction_of(-2.5, False) == "improving"  # e.g. debt-to-equity falling
    assert direction_of(None, True) == "n/a"


def test_history_table() -> None:
    rows = {r.metric: r for r in build_history(company())}
    nm = rows["net_margin"]
    # 12.5% (150/1200), 13.0% (130/1000), 13.333% (120/900)
    assert [round(p.value or 0, 4) for p in nm.values] == [12.5, 13.0, 13.3333]
    assert nm.change_pct == pytest.approx(-3.846154, abs=1e-6)  # (12.5 - 13) / 13 x 100
    assert nm.direction == "declining"
    # D/E 0.5 (450/900) vs 0.525 (420/800): -4.76%; lower is better -> improving
    assert rows["debt_to_equity"].change_pct == pytest.approx(-4.761905, abs=1e-6)
    assert rows["debt_to_equity"].direction == "improving"
    assert rows["free_cash_flow"].values[1].value == 130.0  # reported FCF used when present


# ------------------------------------------------------------------ agent


async def test_agent_findings_and_summary() -> None:
    out = await FundamentalAgent(None).run(
        FundamentalInput(**fixture_company(), analysis_period="1Y")
    )
    assert out.status == "completed" and out.llm_used is False
    titles = [f.title for f in out.findings]
    assert "Revenue grew 20.00% year on year" in titles
    assert "Net margin declined for 2 consecutive years" in titles  # 12.5 < 13.0 < 13.33
    streak = next(f for f in out.findings if f.id == "net_margin_streak")
    assert streak.evidence == ["net_margin"] and streak.direction == "negative"
    assert out.currency_check is not None and out.currency_check.consistent
    assert "Net margin: 12.50%." in out.summary_text
    assert "not predictions" in out.summary_text
    assert out.disclaimer.startswith("For research and educational purposes only")
    # The template text passes the same number guardrail the LLM text must pass.
    from app.agents.fundamental.agent import _allowed_numbers
    from app.llm.guardrails import assert_no_new_numbers

    assert assert_no_new_numbers(out.summary_text, _allowed_numbers(out)).ok


async def test_missing_statements_are_data_gaps() -> None:
    data = fixture_company(
        cashflow_annual=StatementSet(
            available=False, reason="provider returned no cash flow statement"
        ),
    )
    out = await FundamentalAgent(None).run(FundamentalInput(**data, analysis_period="1Y"))
    assert out.status == "partial"
    gaps = {g.field: g for g in out.data_gaps}
    assert gaps["cashflow_annual"].reason == "provider returned no cash flow statement"
    assert "free_cash_flow" in gaps and "ocf_to_net_income" in gaps
    assert out.metric("free_cash_flow").value is None  # type: ignore[union-attr]
    assert out.metric("net_margin").value == pytest.approx(12.5)  # type: ignore[union-attr]


async def test_balance_identity_flags_become_warnings() -> None:
    data = fixture_company()
    flagged = (
        data["balance_annual"]
        .periods[0]
        .model_copy(update={"validation_flags": ["balance_identity_mismatch"]})
    )
    data["balance_annual"] = StatementSet(
        reported_currency="INR", periods=[flagged, *data["balance_annual"].periods[1:]]
    )
    out = await FundamentalAgent(None).run(FundamentalInput(**data, analysis_period="1Y"))
    assert any("balance-sheet identity" in w for w in out.warnings)


async def test_peer_comparison() -> None:
    peers = [fixture_company("PEER1", scale=1.0), fixture_company("PEER2", scale=2.0)]
    # Peer 2 is the fixture doubled: same margins/ROE, P/E 300/15 = 20 for both.
    peers[1]["latest_price"] = LatestPrice(
        value=450.0, date=date(2025, 6, 2), currency="INR"
    )  # P/E 30
    out = await FundamentalAgent(None).run(
        FundamentalInput(
            **fixture_company(),
            analysis_period="1Y",
            peers=[CompanyFundamentals(**x) for x in peers],
        )
    )
    pc = out.peer_comparison
    assert pc is not None and pc.note is None
    assert pc.peer_median["pe_ratio"] == pytest.approx(25.0)  # median(20, 30)
    assert pc.position["pe_ratio"] == "below"  # 20 vs 25
    assert pc.position["net_margin"] == "in_line"  # 12.5 vs 12.5
    assert any(f.id == "peer_pe_ratio" for f in out.findings)


async def test_fewer_than_two_peers_is_said() -> None:
    out = await FundamentalAgent(None).run(
        FundamentalInput(
            **fixture_company(),
            analysis_period="1Y",
            peers=[CompanyFundamentals(**fixture_company("ONLY"))],
        )
    )
    pc = out.peer_comparison
    assert pc is not None and pc.note is not None and "Fewer than 2 peers" in pc.note
    assert all(pos == "unavailable" for pos in pc.position.values())


async def test_no_statements_at_all() -> None:
    empty = StatementSet(available=False, reason="provider returned no income statement")
    data = fixture_company(
        income_annual=empty, income_quarterly=empty, balance_annual=empty, cashflow_annual=empty
    )
    out = await FundamentalAgent(None).run(FundamentalInput(**data, analysis_period="1Y"))
    assert out.status == "partial"
    assert out.metric("market_cap").value == pytest.approx(3000.0)  # type: ignore[union-attr]
    assert all(m.value is None for m in out.metrics if m.name != "market_cap")
    assert out.metric("pe_ratio").status == "invalid_input"  # type: ignore[union-attr]  # statement currency unknown


def test_pe_falls_back_to_a_labelled_estimate_when_no_eps_is_reported() -> None:
    data = fixture_company()
    for key in ("income_annual", "income_quarterly"):
        for p in data[key].periods:
            p.items["eps_diluted"] = None
    company = CompanyFundamentals(**data)
    pe = by_name(calc.compute_all(company))["pe_ratio"]
    net_income = company.income_annual.periods[0].items["net_income"]
    assert net_income is not None and company.shares_outstanding is not None
    assert company.latest_price.value is not None
    eps = net_income / company.shares_outstanding
    assert pe.value == pytest.approx(company.latest_price.value / eps)
    assert "estimated basic EPS" in (pe.period or "")
    assert "net_income / shares_outstanding" in pe.formula
    assert "eps_diluted" not in pe.inputs


async def test_fx_rate_is_sourced_dated_and_applied() -> None:
    frame = pd.DataFrame(
        {"close": [84.0, 85.0, 99.0]},
        index=pd.to_datetime(["2025-05-30", "2025-06-02", "2025-06-03"]),
    )
    registry = ProviderRegistry([FakeProvider(prices=frame, price_currency="INR")])
    found = await fetch_rate(registry, "USD", "INR", date(2025, 6, 2))
    assert found is not None
    fx, source = found
    assert (fx.rate, fx.as_of) == (85.0, date(2025, 6, 2))  # never a later rate
    assert source.source_url and source.as_of_date == fx.as_of

    # a provider answering in another currency is not trusted
    wrong = ProviderRegistry([FakeProvider(prices=frame, price_currency="EUR")])
    assert await fetch_rate(wrong, "USD", "INR", date(2025, 6, 2)) is None
    down = ProviderRegistry([FakeProvider(prices=None)])
    assert await fetch_rate(down, "USD", "INR", date(2025, 6, 2)) is None

    data = fixture_company()
    for key in ("income_annual", "income_quarterly", "balance_annual"):
        data[key].reported_currency = "USD"
    m = by_name(calc.compute_all(CompanyFundamentals(**data), fx))
    base = by_name(calc.compute_all(CompanyFundamentals(**fixture_company())))
    for name in ("pe_ratio", "pb_ratio"):
        assert m[name].value == pytest.approx((base[name].value or 0) / 85.0, abs=1e-6)
        assert m[name].inputs["fx_as_of"] == "2025-06-02"
