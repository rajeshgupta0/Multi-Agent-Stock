"""Risk agent: metrics with known answers, conflict rules, missing agents, flags, scenarios.
All series are SYNTHETIC test data built in this file."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.agents.common.schemas import MetricValue, SecurityRef
from app.agents.fundamental.schemas import FundamentalOutput, HistoryPoint, HistoryRow
from app.agents.news_sentiment.schemas import NewsSentimentOutput, SentimentAggregate
from app.agents.risk import qualitative as ql
from app.agents.risk import risk_metrics as rm
from app.agents.risk.agent import RiskAgent
from app.agents.risk.scenarios import generate_scenarios, template_scenarios
from app.agents.risk.schemas import BenchmarkSeries, RiskBar, RiskConfig, RiskFlag, RiskInput
from app.agents.technical import indicators as ind
from app.agents.technical.schemas import TechnicalConfig, TechnicalOutput
from app.core.markets import Exchange
from tests.llm_helpers import fake_llm

SEC = SecurityRef(symbol="INFY", exchange=Exchange.NSE, currency="INR")
CFG = RiskConfig()


def series(values: list[float], start: date = date(2026, 1, 5)) -> pd.Series:
    days = pd.bdate_range(start, periods=len(values)).date
    return pd.Series(values, index=list(days), dtype=float)


def bars_from(values: list[float], start: date = date(2026, 1, 5)) -> list[RiskBar]:
    s = series(values, start)
    days = pd.bdate_range(start, periods=len(values)).date
    return [RiskBar(date=d, close=float(v)) for d, v in zip(days, s.to_numpy(), strict=True)]


# ------------------------------------------------------------------ drawdown


def test_max_drawdown_known_answer() -> None:
    s = series([100, 120, 90, 95, 130])
    dd = rm.max_drawdown(s)
    assert dd is not None
    assert dd.max_drawdown == pytest.approx(90 / 120 - 1)  # -25%
    idx = list(s.index)
    assert (dd.peak_date, dd.trough_date, dd.recovery_date) == (idx[1], idx[2], idx[4])
    assert (dd.peak_to_trough_days, dd.peak_to_recovery_days) == (1, 3)
    assert dd.underwater.tolist() == pytest.approx([0, 0, -0.25, 95 / 120 - 1, 0])


def test_max_drawdown_not_recovered_and_flat() -> None:
    dd = rm.max_drawdown(series([100, 110, 80, 100]))
    assert dd is not None and dd.recovery_date is None and dd.peak_to_recovery_days is None
    assert dd.max_drawdown == pytest.approx(80 / 110 - 1)
    flat = rm.max_drawdown(series([50, 50, 50]))
    assert flat is not None and flat.max_drawdown == 0
    assert rm.max_drawdown(series([100])) is None


# ------------------------------------------------------------------ VaR / CVaR


def test_historical_var_on_known_distribution() -> None:
    # returns -0.50, -0.49, ..., 0.49 (100 values). 5% quantile (linear): position 99 x 0.05 = 4.95
    # -> -0.46 + 0.95 x 0.01 = -0.4505. Tail <= q: -0.50..-0.46 -> mean -0.48.
    r = pd.Series([(k - 50) / 100 for k in range(100)])
    v = rm.historical_var(r, 0.95)
    assert v is not None
    assert v.var == pytest.approx(0.4505)
    assert v.cvar == pytest.approx(0.48)
    assert (v.n, v.tail_n) == (100, 5)


def test_var_99_and_empty() -> None:
    r = pd.Series(np.linspace(-0.1, 0.1, 201))
    v = rm.historical_var(r, 0.99)
    assert v is not None and v.var == pytest.approx(-float(np.quantile(r, 0.01)))
    assert rm.historical_var(pd.Series(dtype=float)) is None


# ------------------------------------------------------------------ beta / correlation


def closes_from_returns(rets: list[float], start: float = 100.0) -> list[float]:
    out = [start]
    for r in rets:
        out.append(out[-1] * (1 + r))
    return out


def bench_returns(n: int) -> list[float]:
    rng = np.random.default_rng(7)  # test-only synthetic series
    return [float(x) for x in rng.normal(0, 0.01, n)]


def test_beta_of_levered_copy_is_two() -> None:
    rb = bench_returns(120)
    bench = series(closes_from_returns(rb))
    stock = series(closes_from_returns([2 * r for r in rb]))
    res, n = rm.beta_correlation(stock, bench)
    assert res is not None and n == 120
    assert res.beta == pytest.approx(2.0, abs=1e-9)
    assert res.correlation == pytest.approx(1.0, abs=1e-9)


def test_beta_inner_joins_dates() -> None:
    rb = bench_returns(80)
    bench = series(closes_from_returns(rb))
    stock = series(closes_from_returns([-r for r in rb]))
    stock = stock.drop(stock.index[10])  # a missing day in the stock series
    res, n = rm.beta_correlation(stock, bench)
    assert n == 79 and res is not None and res.correlation < -0.9


def test_other_descriptive_stats() -> None:
    r = pd.Series([0.01, -0.02, 0.03, -0.01])
    assert rm.pct_down_days(r) == 0.5
    expected = math.sqrt((0.02**2 + 0.01**2) / 4) * math.sqrt(252)
    assert rm.downside_deviation(r) == pytest.approx(expected)
    s = series([100, 101, 95, 96, 97, 98, 99, 100, 90, 91])
    worst = rm.worst_period(s, None)
    assert worst is not None and worst.ret == pytest.approx(90 / 100 - 1)
    assert rm.period_volatility is ind.period_volatility  # volatility is shared, not duplicated


def test_trading_days_between() -> None:
    assert rm.trading_days_between(date(2026, 12, 4), date(2026, 12, 8)) == 2  # Fri -> Tue
    assert rm.trading_days_between(date(2026, 12, 8), date(2026, 12, 8)) == 0


# ------------------------------------------------------------------ fixtures for agent outputs


def fundamental(
    *,
    de: float | None = 0.5,
    ic: float | None = 10.0,
    fcf: list[float] | None = None,
    margins: str = "stable",
    net_income: float = 100.0,
    period_end: date = date(2026, 3, 31),
) -> FundamentalOutput:
    def metric(name: str, value: float | None) -> MetricValue:
        return MetricValue(
            name=name,
            value=value,
            unit="ratio",
            formula="f",
            status="ok" if value is not None else "unavailable",
            reason=None if value is not None else "n/a",
        )

    def row(name: str, values: list[float], direction: str = "stable") -> HistoryRow:
        pts = [
            HistoryPoint(period_end=period_end.replace(year=period_end.year - i), value=v)
            for i, v in enumerate(values)
        ]
        return HistoryRow(
            metric=name,
            unit="x",
            higher_is_better=True,
            values=pts,
            change_pct=None,
            direction=direction,  # type: ignore[arg-type]
        )

    return FundamentalOutput(
        agent_name="fundamental",
        agent_version="t",
        security=SEC,
        analysis_period="1Y",
        metrics=[metric("debt_to_equity", de), metric("interest_coverage", ic)],
        history=[
            row("free_cash_flow", fcf or [50.0, 40.0]),
            row("operating_margin", [20.0, 22.0], margins),
            row("net_margin", [10.0, 11.0], margins),
            row("net_income", [net_income, 90.0]),
        ],
    )


def technical(trend: str | None, rsi: float | None = 55.0) -> TechnicalOutput:
    metrics = (
        [MetricValue(name="rsi_14", value=rsi, unit="index", formula="f")]
        if rsi is not None
        else []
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


def news(score: float | None, available: bool = True) -> NewsSentimentOutput:
    agg = SentimentAggregate(
        article_count=5,
        scored_count=5,
        counts={"positive": 3, "negative": 1, "neutral": 1, "unavailable": 0},
        shares={"positive": 0.6, "negative": 0.2, "neutral": 0.2},
        recency_weighted_score=score,
        half_life_days=7,
        score_explanation="x",
    )
    return NewsSentimentOutput(
        agent_name="news_sentiment",
        agent_version="t",
        security=SEC,
        analysis_period="1Y",
        aggregate=agg if available else None,
        news_available=available,
        news_reason=None if available else "no news found",
    )


# ------------------------------------------------------------------ conflict rules


@pytest.mark.parametrize(
    ("f", "t", "n", "expected"),
    [
        (fundamental(margins="declining"), technical("upward"), None, ["trend_up_vs_profit_down"]),
        (
            fundamental(margins="improving"),
            technical("downward"),
            None,
            ["trend_down_vs_profit_up"],
        ),
        (None, technical("downward"), news(0.5), ["news_positive_vs_trend_down"]),
        (
            None,
            technical("upward", rsi=75),
            news(-0.4),
            ["news_negative_vs_trend_up", "rsi_overbought_vs_news_negative"],
        ),
        (None, technical("mixed", rsi=25), news(0.3), ["rsi_oversold_vs_news_positive"]),
        (fundamental(margins="stable"), technical("upward"), news(0.1), []),
    ],
)
def test_conflict_rules(f: Any, t: Any, n: Any, expected: list[str]) -> None:
    got = ql.cross_agent_conflicts(ql.signals(f, t, n), CFG)
    assert [c.rule_id for c in got] == expected
    for c in got:
        assert c.finding_a.agent != c.finding_b.agent  # both sides kept, no winner picked
        assert "neither is treated as correct" in c.note


def test_failed_agent_contributes_no_signal() -> None:
    t = technical("upward")
    t.status = "failed"
    assert ql.signals(fundamental(margins="declining"), t, None).trend is None


# ------------------------------------------------------------------ financial flags and sector themes


def test_financial_flags() -> None:
    flags = {
        f.id: f
        for f in ql.financial_flags(
            fundamental(de=2.5, ic=1.2, fcf=[-10.0, -5.0], margins="declining", net_income=-3.0),
            CFG,
        )
    }
    assert set(flags) == {
        "high_debt_to_equity",
        "low_interest_coverage",
        "negative_fcf",
        "declining_margins",
        "negative_earnings",
    }
    assert flags["high_debt_to_equity"].severity == "medium"  # 2.5 > 2 but not > 4
    assert "2.50" in flags["high_debt_to_equity"].detail
    assert ql.financial_flags(fundamental(), CFG) == []
    # thresholds are configurable
    assert ql.financial_flags(fundamental(de=2.5), RiskConfig(debt_to_equity_high=3.0)) == []


def test_sector_themes_are_general() -> None:
    name, themes = ql.sector_themes("Technology", "Information Technology Services")
    assert name == "Information technology services"
    assert any("visa" in t.lower() for t in themes)
    assert ql.sector_themes(None, None) == (None, [])


# ------------------------------------------------------------------ data confidence


def test_data_confidence_scoring() -> None:
    full = ql.data_confidence(
        price_quality=100,
        n_bars=300,
        statuses={
            "fundamental": "completed",
            "technical": "completed",
            "news_sentiment": "completed",
        },
        stale_prices=False,
        stale_statements=False,
        benchmark_ok=True,
    )
    assert (full.score, full.level) == (100, "high")
    weak = ql.data_confidence(
        price_quality=None,
        n_bars=40,
        statuses={},
        stale_prices=True,
        stale_statements=True,
        benchmark_ok=False,
    )
    assert (weak.score, weak.level) == (15, "low")


# ------------------------------------------------------------------ whole agent


def risk_input(**kw: Any) -> RiskInput:
    rb = bench_returns(150)
    base: dict[str, Any] = {
        "security": SEC,
        "company_name": "Infosys Limited",
        "sector": "Technology",
        "industry": "Information Technology Services",
        "currency": "INR",
        "bars": bars_from(closes_from_returns([1.5 * r for r in rb])),
        "price_quality_score": 95,
        "benchmark": BenchmarkSeries(
            symbol="^NSEI", name="NIFTY 50", currency="INR", bars=bars_from(closes_from_returns(rb))
        ),
        "as_of": date(2026, 8, 3),
    }
    base.update(kw)
    return RiskInput(**base)


async def test_missing_agents_are_handled() -> None:
    o = await RiskAgent(None).run(risk_input())
    assert o.status == "partial"
    assert o.agent_statuses == {
        "fundamental": "missing",
        "technical": "missing",
        "news_sentiment": "missing",
    }
    ids = {f.id for f in o.risk_flags}
    assert {
        "agent_fundamental_missing",
        "agent_technical_missing",
        "agent_news_sentiment_missing",
    } <= ids
    m = {x.name: x for x in o.metrics}
    assert m["beta"].value == pytest.approx(1.5, abs=1e-6)  # stock returns = 1.5 x benchmark
    assert m["var_95_1d_pct"].status == "ok" and m["max_drawdown_pct"].value is not None
    assert o.data_confidence is not None and o.data_confidence.level in ("medium", "low")
    assert any("not included" in x for x in o.limitations)
    assert o.cross_agent_conflicts == []
    assert "not predictions" in o.summary_text


async def test_full_run_with_agents_and_conflict() -> None:
    o = await RiskAgent(None).run(
        risk_input(
            fundamental=fundamental(de=2.5, margins="declining"),
            technical=technical("upward", rsi=75),
            news=news(-0.5),
            agent_errors={},
        )
    )
    assert [c.rule_id for c in o.cross_agent_conflicts] == [
        "trend_up_vs_profit_down",
        "news_negative_vs_trend_up",
        "rsi_overbought_vs_news_negative",
    ]
    sector = [f for f in o.risk_flags if f.category == "sector"]
    assert sector and all(f.general and ql.GENERAL_LABEL in f.detail for f in sector)
    assert 2 <= len(o.scenarios) <= 3 and all(s.method == "template" for s in o.scenarios)
    severities = [f.severity for f in o.risk_flags]
    assert severities == sorted(severities, key={"high": 0, "medium": 1, "low": 2}.get)  # type: ignore[arg-type]
    assert o.return_histogram is not None and sum(o.return_histogram.counts) == 150


async def test_short_history_and_currency_mismatch() -> None:
    o = await RiskAgent(None).run(
        risk_input(
            bars=bars_from([100, 101, 99, 102]),
            benchmark=BenchmarkSeries(
                symbol="^GSPC", name="S&P 500", currency="USD", bars=bars_from([1, 2, 3, 4])
            ),
        )
    )
    m = {x.name: x for x in o.metrics}
    assert m["var_95_1d_pct"].value is None and "needs 30 daily returns" in (
        m["var_95_1d_pct"].reason or ""
    )
    assert m["beta"].value is None and "differs from INR" in (m["beta"].reason or "")


async def test_stale_prices_flagged() -> None:
    o = await RiskAgent(None).run(risk_input(as_of=date(2026, 12, 8)))
    assert any(f.id == "stale_prices" for f in o.risk_flags)


async def test_no_prices_fails_cleanly() -> None:
    o = await RiskAgent(None).run(
        risk_input(bars=[], benchmark=None, benchmark_unavailable_reason="no data")
    )
    assert o.status == "failed" and o.error == "no valid closes"


# ------------------------------------------------------------------ scenarios


FLAGS = [
    RiskFlag(
        id="declining_margins",
        category="financial",
        severity="medium",
        title="Declining margins",
        detail="Margins declined.",
    )
]


def test_template_scenarios() -> None:
    s = template_scenarios(
        FLAGS,
        [],
        [
            {
                "id": "event_1",
                "type": "acquisition_merger",
                "title": "Infosys to buy X",
                "confirmation": "Reported by media only",
            }
        ],
    )
    assert [x.title for x in s] == [
        "If the reported acquisition or merger closes",
        "If the margin decline continues",
    ]


async def test_llm_scenarios_are_validated() -> None:
    def bad(_s: str, _u: str) -> dict[str, Any]:
        return {
            "scenarios": [
                {
                    "title": "If margins fall",
                    "description": "There is a 60% probability the stock falls.",
                    "based_on": ["declining_margins"],
                },
                {
                    "title": "If margins recover",
                    "description": "Profitability would improve.",
                    "based_on": ["made_up"],
                },
            ]
        }

    llm, _t = fake_llm(bad)
    scenarios, warnings = await generate_scenarios(llm, "Infosys", FLAGS, [], [])
    assert all(s.method == "template" for s in scenarios) and warnings

    def good(_s: str, _u: str) -> dict[str, Any]:
        return {
            "scenarios": [
                {
                    "title": "If margins keep declining",
                    "description": "Profitability measures would weaken further.",
                    "based_on": ["declining_margins"],
                },
                {
                    "title": "If margins recover",
                    "description": "The concern about profitability would ease.",
                    "based_on": ["declining_margins"],
                },
            ]
        }

    llm2, _t2 = fake_llm(good)
    scenarios, warnings = await generate_scenarios(llm2, "Infosys", FLAGS, [], [])
    assert [s.method for s in scenarios] == ["llm", "llm"] and warnings == []


def test_agent_registered() -> None:
    from app.agents.registry import list_agents

    assert {"risk", "news_sentiment"} <= {a["name"] for a in list_agents()}
    _ = datetime.now(UTC) - timedelta(days=1)
