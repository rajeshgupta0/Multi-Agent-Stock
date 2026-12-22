"""How stored numbers are written in a report. Rounding only; the stored value is unchanged."""

from __future__ import annotations

NA = "Not available"
CURRENCIES = ("INR", "USD")
COUNTS = ("articles", "events", "conflicts", "count", "bars")


def indian_group(value: float, decimals: int = 2) -> str:
    """12345678.9 -> 1,23,45,678.90"""
    text = f"{abs(value):.{decimals}f}"
    whole, _, frac = text.partition(".")
    head, tail = whole[:-3], whole[-3:]
    parts: list[str] = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    grouped = ",".join([*parts, tail])
    return ("-" if value < 0 else "") + grouped + (f".{frac}" if frac else "")


def money(value: float, currency: str) -> str:
    """INR in lakh/crore, USD in million/billion."""
    size = abs(value)
    if currency == "INR":
        if size >= 1e7:
            return f"INR {indian_group(value / 1e7)} crore"
        if size >= 1e5:
            return f"INR {indian_group(value / 1e5)} lakh"
        return f"INR {indian_group(value)}"
    if size >= 1e9:
        return f"{currency} {value / 1e9:,.2f} billion"
    if size >= 1e6:
        return f"{currency} {value / 1e6:,.2f} million"
    return f"{currency} {value:,.2f}"


def show(value: float | None, unit: str | None) -> str:
    if value is None:
        return NA
    u = (unit or "").strip()
    if u in CURRENCIES:
        return money(value, u)
    if u.startswith("%"):
        return f"{value:,.2f}%{u[1:]}"
    if u.startswith(CURRENCIES):  # e.g. "INR per session"
        return f"{u[:3]} {value:,.2f}{u[3:]}"
    if u in COUNTS or u.endswith("days"):
        return f"{value:,.0f} {u}" if float(value).is_integer() else f"{value:,.2f} {u}"
    if u == "x":
        return f"{value:,.2f}x"
    if u.startswith(("index", "score", "ratio")) or not u:
        return f"{value:,.2f}"
    return f"{value:,.2f} {u}"


LABELS = {
    "total_revenue": "Revenue",
    "net_income": "Net income",
    "eps_diluted": "Diluted EPS",
    "eps_diluted_growth": "Diluted EPS growth",
    "revenue_growth_yoy": "Revenue growth (year on year)",
    "revenue_cagr": "Revenue growth per year (CAGR)",
    "net_income_growth": "Net income growth (year on year)",
    "roe": "Return on equity (ROE)",
    "roa": "Return on assets (ROA)",
    "pe_ratio": "Price to earnings (P/E)",
    "pb_ratio": "Price to book (P/B)",
    "market_cap": "Market capitalisation",
    "debt_to_equity": "Debt to equity",
    "fcf_margin": "Free cash flow margin",
    "ocf_to_net_income": "Operating cash flow to net income",
    "hv_20": "Historical volatility (20 days)",
    "hv_60": "Historical volatility (60 days)",
    "hv_full_period": "Historical volatility (full period)",
    "hv_20_median_1y": "Median 20-day volatility (1 year)",
    "macd_line": "MACD line",
    "macd_signal": "MACD signal line",
    "macd_histogram": "MACD histogram",
    "rsi_14": "RSI (14 days)",
    "volatility_annualised": "Annualised volatility",
    "max_drawdown_pct": "Maximum drawdown",
    "current_drawdown_pct": "Current drawdown",
    "var_95_1d_pct": "1-day value at risk (95%)",
    "cvar_95_1d_pct": "1-day expected shortfall (95%)",
    "sentiment_score": "Recency-weighted sentiment score",
}


def label(name: str) -> str:
    if name in LABELS:
        return LABELS[name]
    head, _, tail = name.rpartition("_")
    if head in ("sma", "ema") and tail.isdigit():
        return f"{head.upper()} ({tail} days)"
    return name.replace("_pct", " (%)").replace("_", " ").strip().capitalize()
