"""Historical risk metrics — pure, reproducible pandas/numpy functions.

All of these describe the past price series; none is a forecast. Formulas, periods and
thresholds are documented in docs/calculations.md → "Risk metrics". Volatility reuses the
technical indicator implementation (app.agents.technical.indicators).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from app.agents.technical import indicators as ind

TRADING_DAYS_PER_YEAR = ind.TRADING_DAYS_PER_YEAR

# Re-exported so callers use one volatility definition across agents.
period_volatility = ind.period_volatility
rolling_volatility = ind.rolling_volatility


def simple_returns(close: pd.Series) -> pd.Series:
    """r_t = C_t / C_{t-1} − 1, first value dropped. `close` is indexed by date."""
    return (close / close.shift(1) - 1).dropna()


# ------------------------------------------------------------------ drawdown


@dataclass(frozen=True)
class Drawdown:
    max_drawdown: float
    peak_date: date
    peak_value: float
    trough_date: date
    trough_value: float
    recovery_date: date | None
    peak_to_trough_days: int
    peak_to_recovery_days: int | None
    underwater: pd.Series  # close / running peak − 1


def max_drawdown(close: pd.Series) -> Drawdown | None:
    """running_peak_t = max(C_0..C_t); drawdown_t = C_t / running_peak_t − 1; MDD = min.

    The peak is the running-peak date before the trough; recovery is the first later date
    whose close is at or above that peak. Durations count trading days (bars).
    """
    if len(close) < 2:
        return None
    values = close.to_numpy(dtype=float)
    peak = np.maximum.accumulate(values)
    dd = values / peak - 1
    trough_pos = int(np.argmin(dd))
    mdd = float(dd[trough_pos])
    peak_pos = int(np.argmax(values[: trough_pos + 1]))  # first occurrence of the running peak
    recovery_pos: int | None = None
    if mdd < 0:
        later = np.flatnonzero(values[trough_pos + 1 :] >= values[peak_pos])
        if later.size:
            recovery_pos = trough_pos + 1 + int(later[0])
    idx = list(close.index)
    return Drawdown(
        max_drawdown=mdd,
        peak_date=idx[peak_pos],
        peak_value=float(values[peak_pos]),
        trough_date=idx[trough_pos],
        trough_value=float(values[trough_pos]),
        recovery_date=idx[recovery_pos] if recovery_pos is not None else None,
        peak_to_trough_days=trough_pos - peak_pos,
        peak_to_recovery_days=(recovery_pos - peak_pos) if recovery_pos is not None else None,
        underwater=pd.Series(dd, index=close.index),
    )


# ------------------------------------------------------------------ VaR / CVaR


@dataclass(frozen=True)
class VaRResult:
    var: float  # positive number: loss as a fraction (0.031 = 3.1%)
    cvar: float
    quantile: float  # the return at the (1 − confidence) quantile
    n: int
    tail_n: int


def historical_var(returns: pd.Series, confidence: float = 0.95) -> VaRResult | None:
    """Historical 1-day VaR / CVaR from the empirical distribution of daily simple returns.

    q = quantile(returns, 1 − confidence) with linear interpolation (numpy default);
    VaR = −q; CVaR = −mean(returns ≤ q). Historical, not predictive.
    """
    r = returns.dropna().to_numpy(dtype=float)
    if r.size == 0:
        return None
    q = float(np.quantile(r, 1 - confidence))
    tail = r[r <= q]
    return VaRResult(
        var=-q, cvar=-float(tail.mean()), quantile=q, n=int(r.size), tail_n=int(tail.size)
    )


# ------------------------------------------------------------------ beta / correlation


@dataclass(frozen=True)
class BetaResult:
    beta: float
    correlation: float
    n_overlap: int
    start: date
    end: date


def beta_correlation(
    stock_close: pd.Series, bench_close: pd.Series
) -> tuple[BetaResult | None, int]:
    """Inner-join both close series on date, then daily simple returns of each joined series.
    beta = cov(r_s, r_b) / var(r_b) (both ddof=1); correlation = Pearson r.
    Returns (result or None, number of overlapping returns)."""
    joined = pd.concat({"s": stock_close, "b": bench_close}, axis=1, join="inner").dropna()
    joined = joined.sort_index()
    rets = (joined / joined.shift(1) - 1).dropna()
    n = len(rets)
    if n < 2:
        return None, n
    var_b = float(rets["b"].var(ddof=1))
    if var_b == 0 or math.isnan(var_b):
        return None, n
    cov = float(rets["s"].cov(rets["b"], ddof=1))
    corr = float(rets["s"].corr(rets["b"]))
    return BetaResult(cov / var_b, corr, n, rets.index[0], rets.index[-1]), n


# ------------------------------------------------------------------ other descriptive stats


def downside_deviation(returns: pd.Series, mar: float = 0.0) -> float | None:
    """sqrt(mean(min(r − MAR, 0)²)) × sqrt(252), MAR = 0, over all daily returns."""
    r = returns.dropna().to_numpy(dtype=float)
    if r.size < 2:
        return None
    shortfall = np.minimum(r - mar, 0.0)
    return float(math.sqrt(float(np.mean(shortfall**2))) * math.sqrt(TRADING_DAYS_PER_YEAR))


@dataclass(frozen=True)
class WorstPeriod:
    ret: float
    end_date: date


def worst_period(close: pd.Series, rule: str | None) -> WorstPeriod | None:
    """Worst simple return over calendar periods. rule=None → daily; "W-FRI" weekly and "ME"
    monthly use the last close of each period, and compare consecutive period closes."""
    s = close.copy()
    s.index = pd.DatetimeIndex(pd.to_datetime(s.index))
    if rule is not None:
        s = s.resample(rule).last().dropna()
    r = (s / s.shift(1) - 1).dropna()
    if r.empty:
        return None
    pos = int(np.argmin(r.to_numpy()))
    return WorstPeriod(float(r.iloc[pos]), r.index[pos].date())


def pct_down_days(returns: pd.Series) -> float | None:
    r = returns.dropna()
    if r.empty:
        return None
    return float((r < 0).mean())


def histogram(returns: pd.Series, bins: int) -> tuple[list[float], list[int]]:
    r = returns.dropna().to_numpy(dtype=float)
    if r.size == 0:
        return [], []
    counts, edges = np.histogram(r, bins=bins)
    return [round(float(e), 8) for e in edges], [int(c) for c in counts]


def trading_days_between(start: date, end: date) -> int:
    """Weekdays after `start` up to and including `end` (exchange holidays not excluded)."""
    if end <= start:
        return 0
    one = timedelta(days=1)
    return int(np.busday_count(start + one, end + one))
