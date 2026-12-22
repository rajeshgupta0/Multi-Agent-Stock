"""Static charts for the PDF, rendered server-side with plotly + kaleido.

Charts only draw series already stored in the agent outputs. When rendering fails (kaleido
needs a Chrome browser) the report says so instead.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import structlog

from app.agents.risk.schemas import RiskOutput
from app.agents.technical.schemas import TechnicalOutput

from .models import ChartRef

logger = structlog.get_logger(__name__)

WIDTH, HEIGHT = 900, 340
# chart id -> PNG bytes; raises when rendering is impossible
Renderer = Callable[[dict[str, Any]], dict[str, bytes]]

CHARTS: dict[str, tuple[str, str]] = {
    "price": (
        "Closing price with SMA and EMA",
        "Line chart of daily closing prices with simple and exponential moving averages",
    ),
    "rsi": ("RSI (14 days)", "Line chart of the 14-day RSI with the 30 and 70 levels"),
    "macd": ("MACD (12, 26, 9)", "MACD line, signal line and histogram"),
    "drawdown": (
        "Drawdown from the running peak",
        "Percentage below the running peak close over the analysis period",
    ),
}


def _layout(fig: Any, y_title: str) -> Any:
    fig.update_layout(
        template="plotly_white",
        width=WIDTH,
        height=HEIGHT,
        margin={"l": 60, "r": 15, "t": 30, "b": 35},
        legend={"orientation": "h", "y": 1.12},
        yaxis_title=y_title,
    )
    return fig


def technical_figures(out: TechnicalOutput) -> dict[str, Any]:
    import plotly.graph_objects as go

    data = out.chart_data
    if data is None or not data.dates:
        return {}
    s, x = data.series, data.dates

    def line(key: str, name: str, color: str, width: float = 1.2) -> Any:
        return go.Scatter(x=x, y=s[key], name=name, line={"width": width, "color": color})

    figs: dict[str, Any] = {}
    price = go.Figure(line("close", "Close", "#0f766e", 1.8))
    for key, name, color in (
        ("sma_20", "SMA 20", "#2563eb"),
        ("sma_50", "SMA 50", "#d97706"),
        ("ema_12", "EMA 12", "#7c3aed"),
        ("ema_26", "EMA 26", "#be185d"),
    ):
        if key in s:
            price.add_trace(line(key, name, color))
    figs["price"] = _layout(price, f"Price ({data.units.get('close', out.security.currency)})")
    if "rsi" in s:
        rsi = go.Figure(line("rsi", "RSI 14", "#2563eb"))
        for level in (data.rsi_bands or {"overbought": 70.0, "oversold": 30.0}).values():
            rsi.add_hline(y=level, line_dash="dash", line_color="#64748b")
        rsi.update_yaxes(range=[0, 100])
        figs["rsi"] = _layout(rsi, "RSI")
    if "macd_line" in s and "macd_signal" in s:
        macd = go.Figure()
        if "macd_histogram" in s:
            macd.add_trace(
                go.Bar(x=x, y=s["macd_histogram"], name="Histogram", marker_color="#94a3b8")
            )
        macd.add_trace(line("macd_line", "MACD", "#2563eb"))
        macd.add_trace(line("macd_signal", "Signal", "#d97706"))
        figs["macd"] = _layout(macd, "MACD")
    return figs


def risk_figures(out: RiskOutput) -> dict[str, Any]:
    import plotly.graph_objects as go

    mdd = out.maximum_drawdown
    if mdd is None or not mdd.underwater_dates:
        return {}
    fig = go.Figure(
        go.Scatter(
            x=mdd.underwater_dates,
            y=mdd.underwater_pct,
            fill="tozeroy",
            name="Drawdown",
            line={"color": "#dc2626", "width": 1},
        )
    )
    fig.update_yaxes(ticksuffix="%")
    return {"drawdown": _layout(fig, "Below peak")}


def render_png(figures: dict[str, Any]) -> dict[str, bytes]:
    """One browser for all charts: starting Chrome is the slow part."""
    import tempfile
    from pathlib import Path

    import plotly.io as pio

    if not figures:
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        files = {k: Path(tmp) / f"{k}.png" for k in figures}
        pio.write_images(list(figures.values()), list(files.values()), scale=1.5)
        return {k: p.read_bytes() for k, p in files.items()}


def draw(
    technical: TechnicalOutput | None, risk: RiskOutput | None, render: Renderer | None
) -> tuple[dict[str, bytes], list[ChartRef]]:
    """PNG bytes for the PDF, and a reference per chart saying whether it was drawn."""
    figures: dict[str, Any] = {}
    images: dict[str, bytes] = {}
    failure = "charts are turned off on this server (REPORT_CHARTS_ENABLED)"
    try:
        if technical is not None:
            figures |= technical_figures(technical)
        if risk is not None:
            figures |= risk_figures(risk)
        if render is not None:
            images = render(figures)
    except Exception as exc:  # a chart must never cost the user the report
        logger.warning("report_charts_failed", exc_type=type(exc).__name__)
        failure = f"the chart could not be rendered ({type(exc).__name__})"
    refs = []
    for key, (title, alt) in CHARTS.items():
        if (risk if key == "drawdown" else technical) is None:
            continue  # the section itself is unavailable and says why
        done = key in images
        why = None if done else (failure if key in figures else "no stored series for this chart")
        refs.append(ChartRef(id=key, title=title, alt=alt, rendered=done, reason=why))  # type: ignore[arg-type]
    return images, refs
