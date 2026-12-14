"""Static report charts: rendered from stored series, or a labelled gap when rendering fails."""

from __future__ import annotations

from typing import Any

import pytest

from app.reports import charts


def test_render_failure_is_a_labelled_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_fig: Any) -> str:
        raise RuntimeError("no chrome")

    monkeypatch.setattr(charts, "_png", boom)
    img = charts.render_chart("technical", {"dates": ["2026-12-01"], "series": {"close": [1.0]}})
    assert img.data_uri is None
    assert img.unavailable_reason == "chart could not be rendered (RuntimeError)"
    assert img.alt


def test_figures_draw_only_stored_series() -> None:
    pytest.importorskip("plotly")
    fig = charts._technical(
        {
            "dates": ["2026-12-01", "2026-12-02"],
            "series": {"close": [10.0, 11.0], "sma_20": [None, 10.5]},
            "units": {"close": "INR"},
        }
    )
    assert [t.name for t in fig.data] == ["Close", "SMA 20"]
    assert list(fig.data[0].y) == [10.0, 11.0]
    dd = charts._drawdown(
        {
            "dates": ["2026-12-01", "2026-12-02"],
            "drawdown": [0.0, -0.25],
            "peak_date": "2026-12-01",
            "trough_date": "2026-12-02",
        }
    )
    assert list(dd.data[0].y) == [0.0, -25.0]
    assert len(dd.data) == 3  # series + peak + trough markers
