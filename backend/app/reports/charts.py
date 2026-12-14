"""Static chart images for reports, rendered server-side with plotly + kaleido.

Charts only draw series already stored in the agent outputs. If rendering fails (no browser
for kaleido, timeout), the report shows "chart not available" with the reason instead.
"""

from __future__ import annotations

import base64
from typing import Any

import structlog

from .model import Image

logger = structlog.get_logger(__name__)

WIDTH, HEIGHT = 900, 380


def _png(fig: Any) -> str:
    raw: bytes = fig.to_image(format="png", width=WIDTH, height=HEIGHT, scale=1)
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def _technical(data: dict[str, Any]) -> Any:
    import plotly.graph_objects as go

    dates = data.get("dates", [])
    series: dict[str, list[float | None]] = data.get("series", {})
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=series.get("close", []),
            name="Close",
            line={"width": 1.5, "color": "#0f766e"},
        )
    )
    for key, color in (("sma_20", "#2563eb"), ("sma_50", "#d97706"), ("sma_200", "#7c3aed")):
        if key in series:
            fig.add_trace(
                go.Scatter(
                    x=dates,
                    y=series[key],
                    name=key.upper().replace("_", " "),
                    line={"width": 1, "color": color},
                )
            )
    unit = data.get("units", {}).get("close", "")
    fig.update_layout(
        template="plotly_white",
        margin={"l": 50, "r": 10, "t": 30, "b": 30},
        legend={"orientation": "h", "y": 1.08},
        yaxis_title=f"Price ({unit})" if unit else "Price",
    )
    return fig


def _drawdown(data: dict[str, Any]) -> Any:
    import plotly.graph_objects as go

    dates = data.get("dates", [])
    dd = [v * 100 for v in data.get("drawdown", [])]
    fig = go.Figure(
        go.Scatter(
            x=dates, y=dd, fill="tozeroy", name="Drawdown", line={"color": "#dc2626", "width": 1}
        )
    )
    for key, label, color in (
        ("peak_date", "Peak", "#059669"),
        ("trough_date", "Trough", "#dc2626"),
    ):
        d = data.get(key)
        if d and d in dates:
            fig.add_trace(
                go.Scatter(
                    x=[d],
                    y=[dd[dates.index(d)]],
                    mode="markers+text",
                    text=[label],
                    textposition="bottom center",
                    marker={"size": 9, "color": color},
                    showlegend=False,
                )
            )
    fig.update_layout(
        template="plotly_white",
        margin={"l": 50, "r": 10, "t": 20, "b": 30},
        yaxis_ticksuffix="%",
        showlegend=False,
    )
    return fig


SPECS = {
    "technical": (
        "Closing price with simple moving averages",
        "Line chart of daily closing prices with 20, 50 and 200-day SMAs",
        _technical,
    ),
    "drawdown": (
        "Drawdown (underwater) chart",
        "Percentage below the running peak close, with the peak and trough of the maximum drawdown marked",
        _drawdown,
    ),
}


def render_chart(kind: str, data: dict[str, Any]) -> Image:
    title, alt, build = SPECS[kind]
    try:
        return Image(title=title, alt=alt, data_uri=_png(build(data)))
    except Exception as exc:  # kaleido needs a headless Chrome; never fail the report over a chart
        logger.warning("report_chart_failed", kind=kind, error=type(exc).__name__)
        return Image(
            title=title,
            alt=alt,
            unavailable_reason=f"chart could not be rendered ({type(exc).__name__})",
        )
