"""Module 6 risk rules: volatility, drawdown, financial risks, sector risks, conflicts,
missing/outdated information, scenarios, uncertainty and the overall risk level.

Synthetic inputs only (hand-made series and statements); no real market data is invented here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
import pytest

from app.agents.common.schemas import (
    DataGap,
    MetricValue,
    Provenance,
    SecurityRef,
)
from app.agents.fundamental.schemas import (
    CompanyFundamentals,
    FundamentalOutput,
    LatestPrice,
    StatementPeriodData,
    StatementSet,
)
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk import assessment as asm
from app.agents.risk import risk_metrics as rm
from app.agents.risk.conflicts import conflicting_findings
from app.agents.risk.data_checks import check_information
from app.agents.risk.financial_risks import UNAVAILABLE_REASON, financial_risks
from app.agents.risk.qualitative import Signals
from app.agents.risk.scenarios import (
    NO_EVIDENCE,
    build_drivers,
    generate_scenarios,
    template_scenarios,
    valid_text,
)
from app.agents.risk.schemas import (
    SCENARIO_LABEL,
    FinancialRisk,
    HistoricalVolatility,
    MaximumDrawdown,
    RiskConfig,
    ScenarioDriver,
)
from app.agents.risk.sector_risks import assess_sector_risks
from app.agents.technical.schemas import TechnicalConfig, TechnicalOutput
from app.core.markets import Exchange
from tests.llm_helpers import fake_llm

SEC = SecurityRef(symbol="INFY", exchange=Exchange.NSE, currency="INR")
CFG = RiskConfig()
RET = datetime(2026, 6, 1, tzinfo=UTC)


def series(values: list[float], start: date = date(2026, 1, 5)) -> pd.Series:
    days = pd.bdate_range(start, periods=len(values)).date
    return pd.Series(values, index=list(days), dtype=float)


# ------------------------------------------------------------------ A. volatility


def test_hv_hand_computed_10_day_series() -> None:
    # closes 100,102,101,103,102,104,103,105,104,106 -> 9 log returns
    #   ln(102/100)=0.019803, ln(101/102)=-0.009852, ln(103/101)=0.019608,
    #   ln(102/103)=-0.009756, ln(104/102)=0.019418, ln(103/104)=-0.009662,
    #   ln(105/103)=0.019231, ln(104/105)=-0.009569, ln(106/104)=0.019048
    # mean = 0.058269 / 9 = 0.0064743
    # sample variance (ddof=1) = sum((r - mean)^2) / 8 = 0.00188630 / 8 = 0.00023579
    # daily std = sqrt(0.00023579) = 0.0153554
    # annualised HV = 0.0153554 x sqrt(252) x 100 = 0.0153554 x 15.874508 x 100 = 24.3759 %
    close = series([100, 102, 101, 103, 102, 104, 103, 105, 104, 106])
    st = rm.volatility_stats(close)
    assert st is not None
    assert st.n_returns == 9
    assert st.daily_std_log == pytest.approx(0.0153553864, abs=1e-9)
    assert st.annualised_log == pytest.approx(24.3759202736, abs=1e-6)
    assert st.daily_std_simple == pytest.approx(0.0154307314, abs=1e-9)
    assert st.period_start == close.index[0] and st.period_end == close.index[-1]


@pytest.mark.parametrize(
    ("hv", "bench", "own", "label", "basis"),
    [
        (30.0, 20.0, None, "relatively high", "benchmark"),  # ratio 1.50
        (20.0, 20.0, None, "moderate", "benchmark"),  # ratio 1.00
        (12.0, 20.0, None, "relatively low", "benchmark"),  # ratio 0.60
        (25.0, 20.0, None, "moderate", "benchmark"),  # ratio exactly 1.25 is not "> 1.25"
        (30.0, None, 20.0, "relatively high", "own_history"),  # benchmark missing
        (30.0, None, None, None, None),
    ],
)
def test_volatility_label(
    hv: float, bench: float | None, own: float | None, label: str | None, basis: str | None
) -> None:
    got, b, reason = rm.volatility_label(hv, bench, own, 1.25, 0.75)
    assert (got, b) == (label, basis)
    if basis == "own_history":
        assert "benchmark not available" in reason


def test_benchmark_hv_uses_same_dates() -> None:
    stock = series([100, 101, 102, 103, 104])
    bench = series([10, 11, 10, 11, 10, 11, 10])  # two extra dates after the stock ends
    hv, used = rm.aligned_benchmark_hv(stock, bench)
    assert used == 5 and hv is not None


# ------------------------------------------------------------------ B. drawdown


def test_mdd_1000_to_800_is_minus_20_pct() -> None:
    assert rm.mdd_pct(1000, 800) == pytest.approx(-20.00, abs=1e-12)
    dd = rm.max_drawdown(series([1000, 900, 800, 850]))
    assert dd is not None
    assert rm.mdd_pct(dd.peak_value, dd.trough_value) == pytest.approx(-20.0)


def test_recovery_detection() -> None:
    close = series([100, 120, 90, 110, 121, 100])
    dd = rm.max_drawdown(close)
    assert dd is not None
    assert (dd.peak_value, dd.trough_value) == (120, 90)
    assert dd.recovery_date == close.index[4]  # first close >= 120 again
    assert rm.mdd_pct(dd.peak_value, dd.trough_value) == pytest.approx(-25.0)
    # current drawdown: from the period high 121 to the last close 100
    assert rm.current_drawdown_pct(close) == pytest.approx((100 - 121) / 121 * 100)
    not_rec = rm.max_drawdown(series([100, 120, 90, 110]))
    assert not_rec is not None and not_rec.recovery_date is None


@pytest.mark.parametrize(
    ("mdd", "level"), [(-40.0, "high"), (-30.0, "moderate"), (-20.0, "moderate"), (-15.0, "low")]
)
def test_downside_risk_level(mdd: float, level: str) -> None:
    assert rm.downside_risk_level(mdd, -30, -15) == level


# ------------------------------------------------------------------ C. financial risks


def statements(
    *,
    income: list[dict[str, float | None]] | None = None,
    balance: list[dict[str, float | None]] | None = None,
    cashflow: list[dict[str, float | None]] | None = None,
) -> CompanyFundamentals:
    prov = Provenance(source="yfinance", retrieved_at=RET)
    ends = [date(2026, 3, 31), date(2025, 3, 31), date(2024, 3, 31)]

    def sset(rows: list[dict[str, float | None]] | None) -> StatementSet:
        if rows is None:
            return StatementSet(available=False, reason="not returned")
        return StatementSet(
            periods=[
                StatementPeriodData(fiscal_period_end=e, items=r)
                for e, r in zip(ends, rows, strict=False)
            ],
            provenance=prov,
        )

    return CompanyFundamentals(
        security=SEC,
        latest_price=LatestPrice(value=None, date=None, currency="INR"),
        income_annual=sset(income),
        balance_annual=sset(balance),
        cashflow_annual=sset(cashflow),
    )


def risks(
    st: CompanyFundamentals | None, f: FundamentalOutput | None = None
) -> dict[str, FinancialRisk]:
    return {r.id: r for r in financial_risks(st, f, CFG)}


def test_increasing_debt_rule() -> None:
    rising = statements(
        balance=[
            {"total_debt": 300, "total_equity": 1000},
            {"total_debt": 200},
            {"total_debt": 100},
        ]
    )
    r = risks(rising)["increasing_debt"]
    assert r.status == "identified" and r.severity == "medium"
    assert r.evidence[0].source == "yfinance" and r.evidence[0].period == "FY ending 2026-03-31"
    flat = statements(
        balance=[
            {"total_debt": 100, "total_equity": 1000},
            {"total_debt": 100},
            {"total_debt": 100},
        ]
    )
    assert risks(flat)["increasing_debt"].status == "not_identified"
    high_de = statements(balance=[{"total_debt": 2500, "total_equity": 1000}])
    assert risks(high_de)["increasing_debt"].status == "identified"
    missing = statements(balance=[{"cash": 5.0}])
    m = risks(missing)["increasing_debt"]
    assert m.status == "cannot_confirm" and "total debt" in m.reason


def test_declining_revenue_or_profitability_rule() -> None:
    down = statements(income=[{"total_revenue": 90}, {"total_revenue": 100}])
    assert risks(down)["declining_revenue_profitability"].status == "identified"
    margins = statements(
        income=[
            {"total_revenue": 100, "operating_income": 10, "net_income": 5},
            {"total_revenue": 100, "operating_income": 15, "net_income": 8},
            {"total_revenue": 100, "operating_income": 20, "net_income": 10},
        ]
    )
    r = risks(margins)["declining_revenue_profitability"]
    assert r.status == "identified" and r.severity == "high"  # both margins fell twice
    up = statements(income=[{"total_revenue": 110}, {"total_revenue": 100}])
    assert risks(up)["declining_revenue_profitability"].status == "not_identified"
    none = statements(income=[{"total_revenue": 110}])
    assert risks(none)["declining_revenue_profitability"].status == "cannot_confirm"


def test_reduced_cash_flow_rule() -> None:
    lower = statements(
        cashflow=[{"operating_cash_flow": 80, "free_cash_flow": 10}, {"operating_cash_flow": 100}]
    )
    assert risks(lower)["reduced_cash_flow"].status == "identified"
    neg_fcf = statements(
        cashflow=[{"operating_cash_flow": 120, "free_cash_flow": -5}, {"operating_cash_flow": 100}]
    )
    assert risks(neg_fcf)["reduced_cash_flow"].status == "identified"
    fine = statements(
        cashflow=[{"operating_cash_flow": 120, "free_cash_flow": 30}, {"operating_cash_flow": 100}]
    )
    assert risks(fine)["reduced_cash_flow"].status == "not_identified"
    nothing = statements(cashflow=None)
    r = risks(nothing)["reduced_cash_flow"]
    assert r.status == "cannot_confirm" and "operating cash flow" in r.reason.lower()


def test_weak_financial_stability_rule() -> None:
    weak = statements(
        balance=[{"current_assets": 50, "current_liabilities": 100, "total_equity": 10}],
    )
    assert risks(weak)["weak_financial_stability"].status == "identified"
    low_ic = statements(income=[{"operating_income": 10, "interest_expense": 10}])
    r = risks(low_ic)["weak_financial_stability"]
    assert r.status == "identified" and r.severity == "medium"  # 1.0 < 1.5, not < 1
    negative_equity = statements(balance=[{"total_equity": -5}])
    assert risks(negative_equity)["weak_financial_stability"].severity == "high"
    ok = statements(
        balance=[{"current_assets": 200, "current_liabilities": 100, "total_equity": 500}],
        income=[{"operating_income": 100, "interest_expense": 5}],
    )
    assert risks(ok)["weak_financial_stability"].status == "not_identified"
    assert (
        risks(statements(balance=[{"cash": 1}]))["weak_financial_stability"].status
        == "cannot_confirm"
    )


def test_increasing_operating_expenses_rule() -> None:
    faster = statements(
        income=[
            {"total_revenue": 110, "operating_income": 10},
            {"total_revenue": 100, "operating_income": 20},
        ]
    )  # opex 80 -> 100 (+25%) vs revenue +10%
    r = risks(faster)["increasing_operating_expenses"]
    assert r.status == "identified"
    assert {e.metric for e in r.evidence} == {"operating_expenses", "total_revenue"}
    slower = statements(
        income=[
            {"total_revenue": 120, "operating_income": 30},
            {"total_revenue": 100, "operating_income": 20},
        ]
    )
    assert risks(slower)["increasing_operating_expenses"].status == "not_identified"
    assert (
        risks(statements(income=[{"total_revenue": 120}]))["increasing_operating_expenses"].status
        == "cannot_confirm"
    )


def test_no_fundamental_data_means_cannot_confirm_everything() -> None:
    got = financial_risks(None, None, CFG)
    assert len(got) == 5
    assert all(r.status == "cannot_confirm" and r.reason == UNAVAILABLE_REASON for r in got)
    assert all(r.severity is None for r in got)


# ------------------------------------------------------------------ D. sector risks


def test_sector_risks_general_and_unknown() -> None:
    a = assess_sector_risks("Technology", "Information Technology Services", None)
    assert a.available and len(a.items) == 5
    assert {i.category for i in a.items} == {
        "regulation changes",
        "competition",
        "customer demand",
        "economic conditions",
        "technology change",
    }
    assert all(i.status == "general_sector_consideration" for i in a.items)
    u = assess_sector_risks(None, None, None)
    assert not u.available and u.items == []
    assert u.reason == "sector not available, sector risks cannot be assessed"


# ------------------------------------------------------------------ E. conflicts


def fundamental_out(
    margins: str, price: float | None = None, price_date: str | None = None
) -> FundamentalOutput:
    from tests.unit.test_risk import fundamental

    f = fundamental(margins=margins)
    if price is not None:
        f.metrics.append(
            MetricValue(
                name="market_cap",
                value=price * 10,
                unit="INR",
                formula="price x shares_outstanding",
                inputs={"price": price, "shares_outstanding": 10},
                period=price_date,
            )
        )
    return f


def technical_out(
    trend: str, close: float | None = None, as_of: str | None = None
) -> TechnicalOutput:
    metrics = [MetricValue(name="rsi_14", value=50.0, unit="index", formula="f")]
    if close is not None:
        metrics.append(
            MetricValue(
                name="close",
                value=close,
                unit="INR",
                formula="latest valid close",
                inputs={"as_of": as_of},
            )
        )
    return TechnicalOutput(
        agent_name="technical",
        agent_version="t",
        security=SEC,
        analysis_period="1Y",
        trend=trend,
        metrics=metrics,
        config=TechnicalConfig(),
    )


def test_conflict_types_and_no_winner() -> None:
    got = conflicting_findings(fundamental_out("declining"), technical_out("upward"), None, CFG)
    assert [c.id for c in got] == ["trend_up_vs_profit_down"]
    c = got[0]
    assert c.type == "divergent_signals" and c.agents == ["technical", "fundamental"]
    assert c.why_it_matters and c.evidence
    assert "neither is treated as correct" in c.note


def test_same_fact_difference_is_a_contradiction_only_above_tolerance() -> None:
    f = fundamental_out("stable", price=100.0, price_date="2026-08-03")
    t = technical_out("mixed", close=110.0, as_of="2026-08-03")
    got = conflicting_findings(f, t, None, CFG)
    assert [(c.id, c.type) for c in got] == [("latest_price_mismatch", "contradiction")]
    # a 0.5% difference (rounding / adjustment noise) is not labelled a contradiction
    t2 = technical_out("mixed", close=100.5, as_of="2026-08-03")
    assert conflicting_findings(f, t2, None, CFG) == []
    # different dates: not the same fact, so no contradiction
    t3 = technical_out("mixed", close=110.0, as_of="2026-08-04")
    assert conflicting_findings(f, t3, None, CFG) == []


# ------------------------------------------------------------------ F. missing / outdated


def news_out(articles: list[dict[str, Any]]) -> NewsSentimentOutput:
    return NewsSentimentOutput.model_validate(
        {
            "agent_name": "news_sentiment",
            "agent_version": "t",
            "security": SEC.model_dump(),
            "analysis_period": "1Y",
            "articles": articles,
        }
    )


def article(i: int, url: str, published: datetime | None) -> dict[str, Any]:
    return {
        "id": str(uuid.UUID(int=i)),
        "headline": f"Headline {i}",
        "summary": f"Headline {i}",
        "summary_method": "headline",
        "source_name": "Example Wire",
        "source_type": "news",
        "provider": "test",
        "url": url,  # "" = provider gave no URL
        "published_at": published.isoformat() if published else None,
        "retrieved_at": RET.isoformat(),
        "sentiment": None,
        "confidence": None,
        "method": "unavailable",
        "rationale": None,
    }


def checks(**kw: Any) -> dict[str, Any]:
    days = list(pd.bdate_range(date(2025, 8, 4), date(2026, 7, 31)).date)
    base: dict[str, Any] = {
        "bar_dates": days,
        "price_quality": 95,
        "analysis_period": "1Y",
        "as_of": date(2026, 7, 31),
        "statements": None,
        "fundamental": None,
        "technical": None,
        "news": None,
        "agent_errors": {},
        "cfg": CFG,
    }
    base.update(kw)
    return {i.id: i for i in check_information(**base)}


def test_upstream_unavailable_messages() -> None:
    got = checks()
    assert got["unavailable_fundamental"].detail.startswith(
        "Fundamental analysis unavailable; financial risks could not be assessed."
    )
    assert {"unavailable_technical", "unavailable_news_sentiment"} <= set(got)


def test_outdated_statements_detected() -> None:
    old = statements(income=[{"total_revenue": 1}])  # FY ending 2026-03-31
    got = checks(statements=old, as_of=date(2027, 8, 1))  # 16 months later
    assert "outdated_statements" in got
    assert "older information (FY ending 2026-03-31)" in got["outdated_statements"].detail
    assert "outdated_statements" not in checks(statements=old, as_of=date(2026, 12, 1))


def test_price_checks() -> None:
    days = list(pd.bdate_range(date(2026, 1, 5), periods=60).date)
    gap = days[:20] + days[30:]  # 10 weekdays missing
    got = checks(bar_dates=gap, price_quality=60, as_of=days[-1])
    assert {"incomplete_history", "price_gaps", "low_price_quality"} <= set(got)
    stale = checks(as_of=date(2026, 8, 10))  # last bar 2026-07-31, 6 trading days earlier
    assert "stale_prices" in stale


def test_news_missing_url_date_and_old_news() -> None:
    as_of = date(2026, 7, 31)
    n = news_out(
        [
            article(1, "", datetime(2026, 7, 30, tzinfo=UTC)),
            article(2, "https://example.com/2", None),
            article(3, "https://example.com/3", datetime(2026, 5, 1, tzinfo=UTC)),
        ]
    )
    got = checks(news=n, as_of=as_of)
    assert got["news_missing_url"].evidence == ["Headline 1"]
    assert got["news_missing_date"].evidence == ["Headline 2"]
    assert "old_news" in got and "no_recent_news" not in got
    only_old = news_out([article(3, "https://example.com/3", datetime(2026, 5, 1, tzinfo=UTC))])
    assert "no_recent_news" in checks(news=only_old, as_of=as_of)


def test_upstream_data_gaps_listed() -> None:
    from tests.unit.test_risk import fundamental

    f = fundamental()
    f.data_gaps = [DataGap(field="pe_ratio", reason="no EPS", impact="P/E not computed")]
    got = checks(fundamental=f)
    assert "gap_fundamental_pe_ratio" in got


# ------------------------------------------------------------------ G. scenarios


def _signals(**kw: Any) -> Signals:
    base: dict[str, Any] = {
        "trend": None,
        "rsi": None,
        "rsi_name": None,
        "overbought": None,
        "oversold": None,
        "news_score": None,
        "profitability": None,
        "profitability_evidence": {},
    }
    base.update(kw)
    return Signals(**base)


@pytest.mark.parametrize("trend", [None, "upward", "downward"])
def test_always_three_scenarios(trend: str | None) -> None:
    drivers = build_drivers(
        financial=[],
        signals=_signals(trend=trend),
        sector=None,
        drawdown=None,
        volatility_label=None,
        conflicts=[],
        issues=[],
        cfg=CFG,
    )
    s = template_scenarios(drivers)
    assert [x.kind for x in s] == ["positive", "negative", "uncertain"]
    assert all(x.label == SCENARIO_LABEL for x in s)
    assert all(x.drivers for x in s)


def test_drivers_cite_their_findings() -> None:
    fin = [
        FinancialRisk(
            id="increasing_debt",
            name="Increasing debt",
            status="identified",
            severity="medium",
            reason="Debt rose.",
        ),
        FinancialRisk(
            id="reduced_cash_flow",
            name="Reduced cash flow",
            status="not_identified",
            reason="OCF up.",
        ),
    ]
    d = build_drivers(
        financial=fin,
        signals=_signals(trend="upward", news_score=-0.5),
        sector=None,
        drawdown=None,
        volatility_label="relatively high",
        conflicts=[],
        issues=[],
        cfg=CFG,
    )
    assert [x.source_id for x in d["positive"]] == ["reduced_cash_flow", "technical_trend"]
    assert [x.source_id for x in d["negative"]] == ["increasing_debt", "news_sentiment"]
    assert [x.source_id for x in d["uncertain"]] == ["historical_volatility"]
    empty = build_drivers(
        financial=[],
        signals=_signals(),
        sector=None,
        drawdown=None,
        volatility_label=None,
        conflicts=[],
        issues=[],
        cfg=CFG,
    )
    assert empty["positive"] == [NO_EVIDENCE]


@pytest.mark.parametrize(
    "text",
    [
        "There is a 60% chance the price rises.",
        "The share price will rise.",
        "Investors should buy the stock.",
        "This could lead to a target price of 2000.",
        "Margins would improve by 7 points.",  # 7 is not in the evidence
    ],
)
def test_scenario_text_validation_rejects(text: str) -> None:
    drivers = [
        ScenarioDriver(text="debt keeps rising", source_id="x", evidence="Debt rose 2 years.")
    ]
    assert not valid_text(text, drivers)


async def test_llm_scenario_phrasing_is_validated() -> None:
    drivers = {
        "positive": [
            ScenarioDriver(text="revenue holds up", source_id="r", evidence="Revenue up.")
        ],
        "negative": [
            ScenarioDriver(text="debt keeps rising", source_id="d", evidence="Debt rose.")
        ],
        "uncertain": [NO_EVIDENCE],
    }

    def answer(_s: str, _u: str) -> dict[str, Any]:
        return {
            "positive": "If revenue held up, the company would look steadier.",
            "negative": "Debt will keep rising.",  # 'will' -> rejected
            "uncertain": "Nothing in the data points either way.",
        }

    llm, _t = fake_llm(answer)
    s, warnings = await generate_scenarios(llm, "Infosys", drivers)
    assert [x.method for x in s] == ["llm", "template", "llm"]
    assert len(warnings) == 1 and "negative" in warnings[0]


# ------------------------------------------------------------------ H/I. uncertainty and overall


def vol(label: str | None) -> HistoricalVolatility:
    return HistoricalVolatility(
        available=True,
        annualised_hv=30.0,
        n_returns=250,
        label=label,  # type: ignore[arg-type]
        label_reason="test",
    )


def mdd(level: str | None) -> MaximumDrawdown:
    return MaximumDrawdown(available=True, max_drawdown_pct=-35.0, downside_risk_level=level)  # type: ignore[arg-type]


def fin(*sev: str) -> list[FinancialRisk]:
    return [
        FinancialRisk(id=f"r{i}", name=f"R{i}", status="identified", severity=s, reason="x")  # type: ignore[arg-type]
        for i, s in enumerate(sev)
    ]


@pytest.mark.parametrize(
    ("v", "m", "f", "score", "level"),
    [
        ("relatively low", "low", [], 0, "low"),
        ("moderate", "moderate", [], 2, "low"),
        ("moderate", "moderate", fin("low", "medium"), 3, "moderate"),
        ("relatively high", "high", fin("high"), 6, "high"),
        (
            "relatively high",
            "high",
            fin("high", "high", "high"),
            8,
            "high",
        ),  # financial capped at 4
        (None, None, [], 0, "low"),
    ],
)
def test_overall_risk_level_rule(
    v: str | None, m: str | None, f: list[FinancialRisk], score: int, level: str
) -> None:
    o = asm.overall_risk(vol(v), mdd(m), f, None, CFG)
    assert (o.score, o.level, o.max_score) == (score, level, 10)
    assert [c.name for c in o.score_breakdown] == [
        "volatility",
        "maximum_drawdown",
        "financial_risks",
        "sector_risks",
    ]


def test_uncertainty_always_has_standard_limitations() -> None:
    u = asm.uncertainty(
        vol=None,
        mdd=None,
        financial=[],
        sector=None,
        conflicts=[],
        issues=[],
        price_source=None,
        model_disagreements=0,
        extra_limitations=[],
    )
    assert u.limitations == asm.STANDARD_LIMITATIONS
    assert len(asm.STANDARD_LIMITATIONS) == 5
    cc = FinancialRisk(
        id="x", name="Reduced cash flow", status="cannot_confirm", reason="OCF missing."
    )
    u2 = asm.uncertainty(
        vol=vol("moderate"),
        mdd=mdd("low"),
        financial=[cc],
        sector=None,
        conflicts=[],
        issues=[],
        price_source="yfinance",
        model_disagreements=2,
        extra_limitations=["Extra."],
    )
    assert any("source: yfinance" in k for k in u2.known)
    assert any("cannot be confirmed" in x for x in u2.uncertain)
    assert any("disagreed on 2" in x for x in u2.uncertain)
    assert u2.limitations[-1] == "Extra."
