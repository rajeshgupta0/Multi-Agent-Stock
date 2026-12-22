"""Static report charts: drawn from stored series only, or a labelled gap."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from app.agents.risk.schemas import MaximumDrawdown, RiskOutput
from app.agents.technical.schemas import ChartData, TechnicalOutput
from app.reports import charts
from tests.unit.test_report_traceability import BASE

DAYS = [date(2026, 12, 1) + timedelta(days=i) for i in range(3)]


def technical() -> TechnicalOutput:
    series: dict[str, list[float | None]] = {
        "close": [10.0, 11.0, 12.0],
        "sma_20": [None, 10.5, 11.0],
        "ema_12": [10.0, 10.2, 10.4],
        "rsi": [40.0, 50.0, 60.0],
        "macd_line": [0.1, 0.2, 0.3],
        "macd_signal": [0.1, 0.1, 0.2],
        "macd_histogram": [0.0, 0.1, 0.1],
    }
    return TechnicalOutput(
        agent_name="technical",
        **BASE,
        chart_data=ChartData(dates=DAYS, series=series, units={"close": "INR"}),
    )


def risk() -> RiskOutput:
    mdd = MaximumDrawdown(available=True, underwater_dates=DAYS, underwater_pct=[0.0, -5.0, -2.0])
    return RiskOutput(agent_name="risk", **BASE, maximum_drawdown=mdd)


def test_figures_draw_only_stored_series() -> None:
    figs = charts.technical_figures(technical())
    assert set(figs) == {"price", "rsi", "macd"}
    assert [t.name for t in figs["price"].data] == ["Close", "SMA 20", "EMA 12"]
    assert list(figs["price"].data[0].y) == [10.0, 11.0, 12.0]
    assert list(charts.risk_figures(risk())["drawdown"].data[0].y) == [0.0, -5.0, -2.0]


def test_all_four_charts_are_rendered() -> None:
    images, refs = charts.draw(technical(), risk(), lambda figs: dict.fromkeys(figs, b"png"))
    assert set(images) == {"price", "rsi", "macd", "drawdown"}
    assert all(r.rendered and r.reason is None and r.alt for r in refs)


def test_render_failure_is_a_labelled_gap() -> None:
    def boom(_figs: dict[str, Any]) -> dict[str, bytes]:
        raise RuntimeError("no chrome")

    images, refs = charts.draw(technical(), risk(), boom)
    assert images == {} and len(refs) == 4
    assert {r.reason for r in refs} == {"the chart could not be rendered (RuntimeError)"}


@pytest.mark.parametrize("agent", ["technical", "risk"])
def test_no_chart_is_listed_for_an_unavailable_agent(agent: str) -> None:
    t, r = (None, risk()) if agent == "technical" else (technical(), None)
    _, refs = charts.draw(t, r, None)
    assert {c.id for c in refs} == (
        {"drawdown"} if agent == "technical" else {"price", "rsi", "macd"}
    )
    assert all("REPORT_CHARTS_ENABLED" in (c.reason or "") for c in refs)
