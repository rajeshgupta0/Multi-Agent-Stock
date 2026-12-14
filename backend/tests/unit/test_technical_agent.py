"""Technical agent: conditions, insufficient-data states, display window, chart data, config."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from app.agents.common.schemas import SecurityRef
from app.agents.technical.agent import TechnicalAgent
from app.agents.technical.schemas import Bar, TechnicalConfig, TechnicalInput, TechnicalOutput
from app.core.markets import Exchange
from app.llm.guardrails import assert_no_new_numbers

SEC = SecurityRef(symbol="TEST", exchange=Exchange.NSE, currency="INR")


def bars_from(closes: list[float], start: date = date(2024, 1, 1)) -> list[Bar]:
    """Synthetic bars on consecutive weekdays (test input only)."""
    out: list[Bar] = []
    d = start
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(Bar(date=d, open=c, high=c * 1.01, low=c * 0.99, close=c, volume=1000.0))
        d += timedelta(days=1)
    return out


def walk(n: int, seed: int = 3, drift: float = 0.0005) -> list[float]:
    rng = np.random.default_rng(seed)
    return [float(x) for x in 100 * np.exp(np.cumsum(rng.normal(drift, 0.012, n)))]


async def run(closes: list[float], **kw: Any) -> TechnicalOutput:
    inp = TechnicalInput(
        security=SEC, analysis_period="1Y", bars=bars_from(closes), currency="INR", **kw
    )
    return await TechnicalAgent(None).run(inp)


async def test_full_run_produces_metrics_conditions_and_charts() -> None:
    out = await run(walk(400))
    assert out.status == "completed"
    names = {m.name for m in out.metrics}
    for expected in (
        "sma_5",
        "sma_20",
        "sma_50",
        "sma_200",
        "ema_12",
        "ema_26",
        "rsi_14",
        "macd_line",
        "macd_signal",
        "macd_histogram",
        "hv_20",
        "hv_60",
        "hv_full_period",
        "trend_slope",
        "hv_20_median_1y",
    ):
        assert expected in names, expected
    ids = {f.id for f in out.findings}
    assert {
        "rsi_zone",
        "macd_position",
        "close_vs_sma_20",
        "close_vs_sma_50",
        "close_vs_ema_20",
        "sma50_vs_sma200",
        "trend",
        "volatility_regime",
    } <= ids
    chart = out.chart_data
    assert chart is not None
    assert len(chart.dates) == 400
    for key in (
        "close",
        "volume",
        "sma_20",
        "ema_12",
        "rsi",
        "macd_line",
        "macd_signal",
        "macd_histogram",
        "hv_20",
        "hv_60",
    ):
        assert len(chart.series[key]) == 400
    assert chart.series["sma_200"][198] is None and chart.series["sma_200"][199] is not None
    assert chart.rsi_bands == {"overbought": 70.0, "oversold": 30.0}
    assert {e.indicator for e in out.methodology} >= {
        "SMA",
        "EMA",
        "RSI",
        "MACD",
        "Historical volatility",
        "Trend",
    }
    assert out.summary_text.endswith(
        "These indicators describe historical conditions and are not predictions."
    )


async def test_template_text_passes_guardrail() -> None:
    from app.agents.technical.agent import _allowed

    out = await run(walk(400))
    check = assert_no_new_numbers(out.summary_text, _allowed(out, TechnicalConfig()))
    assert check.ok, check.violations


async def test_insufficient_data_states() -> None:
    out = await run(walk(30))
    m = {x.name: x for x in out.metrics}
    assert out.status == "partial"
    assert (
        m["sma_50"].status == "insufficient_data"
        and m["sma_50"].reason == "needs 50 valid closes, has 30"
    )
    assert m["sma_200"].reason == "needs 200 valid closes, has 30"
    assert m["macd_signal"].reason == "needs 34 valid closes, has 30"
    assert m["hv_60"].reason == "needs 61 valid closes, has 30"
    assert m["rsi_14"].status == "ok" and m["sma_20"].status == "ok"
    gaps = {g.field for g in out.data_gaps}
    assert {"sma_50", "sma_200", "macd_signal", "hv_60"} <= gaps
    trend = next(f for f in out.findings if f.id == "trend")
    assert "20-day versions" in trend.detail
    assert "Not available (insufficient history)" in out.summary_text


async def test_no_bars() -> None:
    out = await run([])
    assert out.status == "failed" and out.chart_data is None
    assert out.metrics and all(m.value is None for m in out.metrics)


async def test_flat_prices_rsi_50_with_note() -> None:
    out = await run([100.0] * 40)
    rsi = out.metric("rsi_14")
    assert rsi is not None and rsi.value == 50.0 and "flat" in (rsi.reason or "")


async def test_overbought_condition_text() -> None:
    closes = [100 + i for i in range(40)]  # steadily rising: RSI 100
    out = await run([float(c) for c in closes])
    rsi = next(f for f in out.findings if f.id == "rsi_zone")
    assert rsi.title == "RSI(14) is 100.00, in the overbought zone (>70)"


async def test_display_window_trims_charts_and_crossovers() -> None:
    closes = walk(400, seed=11, drift=0.0)
    bars = bars_from(closes)
    display_from = bars[300].date
    inp = TechnicalInput(
        security=SEC, analysis_period="3M", bars=bars, currency="INR", display_from=display_from
    )
    out = await TechnicalAgent(None).run(inp)
    assert out.chart_data is not None and out.chart_data.dates[0] == display_from
    assert len(out.chart_data.dates) == 100
    assert all(c.date >= display_from for c in out.macd_crossovers)
    assert all(mk.date >= display_from for mk in out.chart_data.markers)
    # Indicators still use the full history: SMA200 is defined from the first displayed bar.
    assert out.chart_data.series["sma_200"][0] is not None
    for c in out.macd_crossovers:
        assert c.sessions_ago == 399 - [b.date for b in bars].index(c.date)


def test_config_bounds() -> None:
    TechnicalConfig(sma_periods=[10, 30], rsi_period=21)
    for bad in (
        {"sma_periods": [1]},
        {"sma_periods": [300]},
        {"rsi_period": 1},
        {"macd_fast": 26, "macd_slow": 12},
        {"oversold": 80, "overbought": 70},
        {"unknown": 1},
    ):
        with pytest.raises(ValidationError):
            TechnicalConfig(**bad)
