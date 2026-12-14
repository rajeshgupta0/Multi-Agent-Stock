"""Predefined technical conditions. Each becomes a Finding that states the values that
triggered it. Conditions describe past/current readings; they are not signals or predictions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import pandas as pd

from app.agents.common.schemas import Finding
from app.agents.technical.indicators import TrendResult

MIN_HV_HISTORY = 60  # HV values needed before comparing with the 1-year median
HV_MEDIAN_LOOKBACK = 252  # "1 year" of daily HV values


def _fmt(v: float) -> str:
    return f"{v:,.2f}"


@dataclass(frozen=True)
class LatestReadings:
    date: date
    close: float
    rsi: float | None
    macd_line: float | None
    macd_signal: float | None
    sma: dict[int, float | None]
    ema: dict[int, float | None]


def rsi_zone(rsi: float | None, overbought: float, oversold: float, period: int) -> Finding | None:
    if rsi is None:
        return None
    if rsi > overbought:
        zone, direction = f"overbought zone (>{overbought:g})", "neutral"
    elif rsi < oversold:
        zone, direction = f"oversold zone (<{oversold:g})", "neutral"
    else:
        zone, direction = f"between {oversold:g} and {overbought:g}", "neutral"
    return Finding(
        id="rsi_zone",
        title=f"RSI({period}) is {_fmt(rsi)}, {'in the ' if 'zone' in zone else ''}{zone}",
        detail=(
            f"RSI({period}) = {_fmt(rsi)}. Readings above {overbought:g} or below {oversold:g} are "
            "commonly used reference zones; they describe recent price momentum, not what comes next."
        ),
        direction=direction,  # type: ignore[arg-type]
        evidence=[f"rsi_{period}"],
        confidence="high",
    )


def macd_position(
    line: float | None,
    signal: float | None,
    last_cross: tuple[date, str, int] | None,
) -> Finding | None:
    if line is None or signal is None:
        return None
    rel = "above" if line > signal else "below" if line < signal else "equal to"
    cross_text = ""
    if last_cross is not None:
        d, kind, ago = last_cross
        word = "above" if kind == "bullish" else "below"
        cross_text = (
            f" The most recent crossover was on {d.isoformat()}, {ago} session"
            f"{'s' if ago != 1 else ''} ago, when the MACD line moved {word} the signal line."
        )
    return Finding(
        id="macd_position",
        title=f"MACD line ({_fmt(line)}) is {rel} its signal line ({_fmt(signal)})",
        detail=f"MACD histogram = {_fmt(line - signal)}.{cross_text}",
        direction="positive" if line > signal else "negative" if line < signal else "neutral",
        evidence=["macd_line", "macd_signal", "macd_histogram"],
        confidence="high",
    )


def price_vs_averages(r: LatestReadings) -> list[Finding]:
    out: list[Finding] = []
    pairs: list[tuple[str, str, float | None]] = []
    for n in (20, 50):
        if n in r.sma:
            pairs.append((f"sma_{n}", f"{n}-day SMA", r.sma[n]))
    if 20 in r.ema:
        pairs.append(("ema_20", "20-day EMA", r.ema[20]))
    for key, label, value in pairs:
        if value is None:
            continue
        rel = "above" if r.close > value else "below" if r.close < value else "equal to"
        out.append(
            Finding(
                id=f"close_vs_{key}",
                title=f"Close ({_fmt(r.close)}) is {rel} its {label} ({_fmt(value)})",
                detail=f"Latest close on {r.date.isoformat()} compared with the {label}.",
                direction="positive"
                if r.close > value
                else "negative"
                if r.close < value
                else "neutral",
                evidence=["close", key],
                confidence="high",
            )
        )
    return out


def golden_death_cross(
    sma50: float | None,
    sma200: float | None,
    last_cross: tuple[date, str, int] | None,
) -> Finding | None:
    if sma50 is None or sma200 is None:
        return None
    above = sma50 > sma200
    detail = f"SMA50 = {_fmt(sma50)}, SMA200 = {_fmt(sma200)}."
    if last_cross is not None:
        d, kind, ago = last_cross
        name = "golden cross" if kind == "bullish" else "death cross"
        detail += f" Most recent {name} on {d.isoformat()} ({ago} sessions ago)."
    return Finding(
        id="sma50_vs_sma200",
        title=f"SMA50 is {'above' if above else 'below'} SMA200"
        + (" (golden cross state)" if above else " (death cross state)"),
        detail=detail,
        direction="positive" if above else "negative",
        evidence=["sma_50", "sma_200"],
        confidence="medium",
    )


def trend_finding(t: TrendResult | None) -> Finding | None:
    if t is None:
        return None
    detail = (
        f"Close {_fmt(t.close)} vs SMA{t.window} {_fmt(t.sma_long)}; SMA{t.short_window} "
        f"{_fmt(t.sma_short)} vs SMA{t.window}; regression slope of the last {t.window} closes "
        f"{t.slope:.4f} per session."
    )
    if t.note:
        detail += f" Note: {t.note}."
    return Finding(
        id="trend",
        title=f"Trend over the last {t.window} sessions: {t.classification}",
        detail=detail,
        direction={"upward": "positive", "downward": "negative"}.get(t.classification, "mixed"),  # type: ignore[arg-type]
        evidence=["trend_slope", f"sma_{t.window}", f"sma_{t.short_window}", "close"],
        confidence="medium",
    )


@dataclass(frozen=True)
class VolatilityRegime:
    current: float
    median: float
    regime: str  # higher | lower | similar
    lookback: int


def volatility_regime(hv20: pd.Series, band_pct: float) -> VolatilityRegime | None:
    values = hv20.dropna()
    if len(values) < MIN_HV_HISTORY:
        return None
    current = float(values.iloc[-1])
    window = values.iloc[-HV_MEDIAN_LOOKBACK:]
    median = float(window.median())
    if median == 0 or math.isnan(median):
        return None
    rel = (current - median) / median * 100
    regime = "similar" if abs(rel) <= band_pct else "higher" if rel > 0 else "lower"
    return VolatilityRegime(current, median, regime, len(window))


def volatility_finding(v: VolatilityRegime | None, band_pct: float) -> Finding | None:
    if v is None:
        return None
    return Finding(
        id="volatility_regime",
        title=f"20-day volatility ({_fmt(v.current)}%) is {v.regime} than its 1-year median ({_fmt(v.median)}%)"
        if v.regime != "similar"
        else f"20-day volatility ({_fmt(v.current)}%) is similar to its 1-year median ({_fmt(v.median)}%)",
        detail=(
            f"Annualised 20-day historical volatility compared with the median of the last "
            f"{v.lookback} daily values; within ±{band_pct:g}% counts as similar."
        ),
        direction="neutral",
        evidence=["hv_20"],
        confidence="medium",
    )
