"""Technical indicators — pure pandas/numpy, close-based. See docs/calculations.md →
"Technical indicators" for formulas, periods and seeding choices.

All functions take a float Series of valid closes in date order (no NaN) and return Series
aligned to it. Values before an indicator has enough data are NaN; nothing is back-filled.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252


def needs(n_required: int, n_available: int) -> str:
    return f"needs {n_required} valid closes, has {n_available}"


# ------------------------------------------------------------------ moving averages


def sma(close: pd.Series, n: int) -> pd.Series:
    """Simple moving average: mean of the last n closes. First n-1 values are NaN."""
    return close.rolling(window=n, min_periods=n).mean()


def ema(values: pd.Series, n: int) -> pd.Series:
    """Exponential moving average, alpha = 2/(n+1).

    Seeding: the first EMA value is the SMA of the first n valid values, placed at the n-th
    value; after that EMA_t = alpha * x_t + (1 - alpha) * EMA_{t-1}. Leading NaNs in `values`
    (e.g. the MACD line before it exists) are skipped before seeding.
    """
    arr = values.to_numpy(dtype=float)
    out = np.full(arr.shape, np.nan)
    valid = np.flatnonzero(~np.isnan(arr))
    if len(valid) < n:
        return pd.Series(out, index=values.index)
    start = int(valid[0])
    if np.isnan(arr[start : start + n]).any():
        raise ValueError("ema expects contiguous values after the first valid one")
    alpha = 2.0 / (n + 1)
    seed_idx = start + n - 1
    out[seed_idx] = arr[start : start + n].mean()
    for t in range(seed_idx + 1, len(arr)):
        out[t] = alpha * arr[t] + (1 - alpha) * out[t - 1]
    return pd.Series(out, index=values.index)


# ------------------------------------------------------------------ RSI


@dataclass(frozen=True)
class RSIResult:
    rsi: pd.Series
    avg_gain: pd.Series
    avg_loss: pd.Series
    flat_points: int  # points where both averages were 0 (RSI set to 50)


def rsi_wilder(close: pd.Series, n: int = 14) -> RSIResult:
    """RSI with Wilder's smoothing.

    change_t = C_t - C_{t-1}; gain = max(change, 0); loss = max(-change, 0).
    The first averages (at index n) are simple means of the first n gains / losses.
    Then avg_t = (avg_{t-1} * (n - 1) + value_t) / n.
    RS = avg_gain / avg_loss; RSI = 100 - 100 / (1 + RS).
    avg_loss = 0 with avg_gain > 0 -> RSI 100; both 0 (flat prices) -> RSI 50.
    """
    c = close.to_numpy(dtype=float)
    size = len(c)
    rsi = np.full(size, np.nan)
    ag = np.full(size, np.nan)
    al = np.full(size, np.nan)
    flat = 0
    if size >= n + 1:
        change = np.diff(c)
        gains = np.where(change > 0, change, 0.0)
        losses = np.where(change < 0, -change, 0.0)
        ag[n] = gains[:n].mean()
        al[n] = losses[:n].mean()
        for t in range(n + 1, size):
            ag[t] = (ag[t - 1] * (n - 1) + gains[t - 1]) / n
            al[t] = (al[t - 1] * (n - 1) + losses[t - 1]) / n
        for t in range(n, size):
            if al[t] == 0 and ag[t] == 0:
                rsi[t] = 50.0
                flat += 1
            elif al[t] == 0:
                rsi[t] = 100.0
            else:
                rsi[t] = 100.0 - 100.0 / (1.0 + ag[t] / al[t])
    idx = close.index
    return RSIResult(
        pd.Series(rsi, index=idx), pd.Series(ag, index=idx), pd.Series(al, index=idx), flat
    )


# ------------------------------------------------------------------ MACD


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """MACD line = EMA_fast - EMA_slow; signal = EMA_signal of the line (seeded with the SMA of
    its first `signal` values); histogram = line - signal."""
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return pd.DataFrame({"line": line, "signal": sig, "histogram": line - sig})


@dataclass(frozen=True)
class Crossover:
    position: int
    kind: str  # "bullish" (line crosses above signal) | "bearish"


def histogram_crossovers(hist: pd.Series) -> list[Crossover]:
    """Sign changes of the MACD histogram. A zero value does not count as a sign; the
    crossover is dated at the first bar with the new sign."""
    out: list[Crossover] = []
    prev_sign = 0
    for pos, v in enumerate(hist.to_numpy(dtype=float)):
        if math.isnan(v) or v == 0:
            continue
        sign = 1 if v > 0 else -1
        if prev_sign != 0 and sign != prev_sign:
            out.append(Crossover(pos, "bullish" if sign > 0 else "bearish"))
        prev_sign = sign
    return out


def line_crossovers(fast: pd.Series, slow: pd.Series) -> list[Crossover]:
    """Crossings of two lines (e.g. SMA50 vs SMA200): sign changes of fast - slow."""
    return histogram_crossovers(fast - slow)


# ------------------------------------------------------------------ volatility


def log_returns(close: pd.Series) -> pd.Series:
    """r_t = ln(C_t / C_{t-1})."""
    return pd.Series(np.log(close / close.shift(1)), index=close.index)


def rolling_volatility(close: pd.Series, window: int) -> pd.Series:
    """Rolling std (ddof=1) of daily log returns over `window` returns, x sqrt(252) x 100 (%)."""
    r = log_returns(close)
    return (
        r.rolling(window=window, min_periods=window).std(ddof=1)
        * math.sqrt(TRADING_DAYS_PER_YEAR)
        * 100
    )


def period_volatility(close: pd.Series) -> float | None:
    """Std (ddof=1) of all daily log returns in the series, annualised (%)."""
    r = log_returns(close).dropna()
    if len(r) < 2:
        return None
    return float(r.std(ddof=1) * math.sqrt(TRADING_DAYS_PER_YEAR) * 100)


# ------------------------------------------------------------------ trend


def regression_slope(values: pd.Series) -> float:
    """Slope of an ordinary least-squares line through (0..k-1, values), per bar."""
    y = values.to_numpy(dtype=float)
    x = np.arange(len(y), dtype=float)
    slope, _intercept = np.polyfit(x, y, 1)
    return float(slope)


@dataclass(frozen=True)
class TrendResult:
    classification: str  # "upward" | "downward" | "mixed"
    window: int  # 50, or 20 when fewer than 50 bars
    short_window: int  # 20, or 5 in the fallback
    close: float
    sma_short: float
    sma_long: float
    slope: float
    note: str | None


def classify_trend(
    close: pd.Series, long_window: int = 50, short_window: int = 20
) -> TrendResult | None:
    """Upward if close > SMA_long AND SMA_short > SMA_long AND the regression slope of the last
    `long_window` closes > 0; downward if all three are reversed; otherwise mixed.
    With fewer than `long_window` bars, the 20-day versions are used (SMA5 vs SMA20, slope of
    the last 20 closes). Needs at least 20 bars."""
    n = len(close)
    note = None
    lw, sw = long_window, short_window
    if n < lw:
        if n < 20:
            return None
        lw, sw = 20, 5
        note = (
            f"fewer than {long_window} bars: 20-day versions used (SMA5 vs SMA20, 20-close slope)"
        )
    last = float(close.iloc[-1])
    s_long = float(close.iloc[-lw:].mean())
    s_short = float(close.iloc[-sw:].mean())
    slope = regression_slope(close.iloc[-lw:])
    if last > s_long and s_short > s_long and slope > 0:
        cls = "upward"
    elif last < s_long and s_short < s_long and slope < 0:
        cls = "downward"
    else:
        cls = "mixed"
    return TrendResult(cls, lw, sw, last, s_short, s_long, slope, note)
