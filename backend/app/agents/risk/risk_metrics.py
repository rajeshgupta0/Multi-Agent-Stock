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


# ------------------------------------------------------------------ Module 6: volatility (A)


@dataclass(frozen=True)
class VolatilityStats:
    n_returns: int
    period_start: date
    period_end: date
    daily_std_log: float  # fraction, ddof=1
    annualised_log: float  # %, the main HV figure
    daily_std_simple: float  # fraction, ddof=1
    annualised_simple: float  # %


def volatility_stats(close: pd.Series) -> VolatilityStats | None:
    """Daily std (ddof=1) of log and of simple returns over the whole series, and each
    annualised as daily_std x sqrt(252) x 100. Needs 3 closes (2 returns). The log-return
    figure is the Technical agent's own implementation (ind.period_volatility)."""
    log_r = ind.log_returns(close).dropna()
    simple_r = simple_returns(close)
    if len(log_r) < 2:
        return None
    annual_log = ind.period_volatility(close)
    if annual_log is None:
        return None
    daily_log = float(log_r.std(ddof=1))
    daily_simple = float(simple_r.std(ddof=1))
    root = math.sqrt(TRADING_DAYS_PER_YEAR)
    return VolatilityStats(
        n_returns=len(log_r),
        period_start=close.index[0],
        period_end=close.index[-1],
        daily_std_log=daily_log,
        annualised_log=annual_log,
        daily_std_simple=daily_simple,
        annualised_simple=daily_simple * root * 100,
    )


def own_median_hv(close: pd.Series, window: int, days: int) -> tuple[float | None, str | None]:
    """Median of the `window`-day rolling HV (log returns, annualised %) over the last `days`
    closes of the series: the stock's own recent typical volatility."""
    roll = ind.rolling_volatility(close.iloc[-days:] if len(close) > days else close, window)
    roll = roll.dropna()
    if roll.empty:
        return None, f"needs {window + 1} valid closes for a {window}-day rolling volatility"
    return float(roll.median()), None


def aligned_benchmark_hv(
    stock_close: pd.Series, bench_close: pd.Series
) -> tuple[float | None, int]:
    """Benchmark HV over the SAME dates as the stock: benchmark closes on the stock's trading
    dates (inner join), then the same log-return method. Returns (HV %, closes used)."""
    joined = pd.concat({"s": stock_close, "b": bench_close}, axis=1, join="inner").dropna()
    joined = joined.sort_index()
    if len(joined) < 3:
        return None, len(joined)
    return ind.period_volatility(joined["b"]), len(joined)


def volatility_label(
    hv: float | None,
    benchmark_hv: float | None,
    own_median: float | None,
    high_ratio: float,
    low_ratio: float,
) -> tuple[str | None, str | None, str]:
    """Label rule (docs/calculations.md): compare with the benchmark HV when available,
    otherwise with the stock's own 1-year median rolling HV.
    ratio > high_ratio: "relatively high"; ratio < low_ratio: "relatively low"; else "moderate".
    Returns (label, basis, reason)."""
    if hv is None:
        return None, None, "volatility not available"
    if benchmark_hv is not None and benchmark_hv > 0:
        ref, basis, what = benchmark_hv, "benchmark", "the benchmark index over the same dates"
    elif own_median is not None and own_median > 0:
        ref, basis = own_median, "own_history"
        what = "the stock's own 1-year median rolling volatility (benchmark not available)"
    else:
        return None, None, "no benchmark and no own-history reference available"
    ratio = hv / ref
    if ratio > high_ratio:
        label = "relatively high"
    elif ratio < low_ratio:
        label = "relatively low"
    else:
        label = "moderate"
    reason = (
        f"{hv:.2f}% vs {ref:.2f}% for {what}: ratio {ratio:.2f} "
        f"(high above {high_ratio:.2f}, low below {low_ratio:.2f})"
    )
    return label, basis, reason


# ------------------------------------------------------------------ Module 6: drawdown (B)


def mdd_pct(peak: float, trough: float) -> float:
    """MDD % = ((Trough - Previous Peak) / Previous Peak) x 100. 1000 -> 800 gives -20.0."""
    return (trough - peak) / peak * 100


def current_drawdown_pct(close: pd.Series) -> float | None:
    """From the highest close in the period to the latest close, %."""
    if close.empty:
        return None
    return mdd_pct(float(close.max()), float(close.iloc[-1]))


def downside_risk_level(mdd: float | None, high_pct: float, moderate_pct: float) -> str | None:
    """ "high" if MDD is worse than high_pct (default -30%), "moderate" if worse than
    moderate_pct (default -15%), otherwise "low"."""
    if mdd is None:
        return None
    if mdd < high_pct:
        return "high"
    if mdd < moderate_pct:
        return "moderate"
    return "low"
