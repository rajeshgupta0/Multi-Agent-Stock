"""Property-based tests (hypothesis) for indicator and risk-metric invariants.

Inputs are generated price series (strictly positive floats); no market data is involved.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.agents.risk import risk_metrics as rm
from app.agents.technical import indicators as ind

PRICE = st.floats(min_value=0.01, max_value=1e6, allow_nan=False, allow_infinity=False)
SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def series(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2020-01-01", periods=len(values), freq="B"))


prices = st.lists(PRICE, min_size=2, max_size=300).map(series)


@SETTINGS
@given(value=PRICE, length=st.integers(1, 250), n=st.integers(1, 60))
def test_sma_of_constant_series_is_the_constant(value: float, length: int, n: int) -> None:
    out = ind.sma(series([value] * length), n)
    assert out.iloc[: n - 1].isna().all()  # insufficient history -> no value
    defined = out.dropna()
    assert len(defined) == max(0, length - n + 1)
    assert np.allclose(defined.to_numpy(), value, rtol=1e-12)


@SETTINGS
@given(value=PRICE, length=st.integers(1, 250), n=st.integers(1, 60))
def test_ema_of_constant_series_is_the_constant(value: float, length: int, n: int) -> None:
    defined = ind.ema(series([value] * length), n).dropna()
    assert np.allclose(defined.to_numpy(), value, rtol=1e-12)


@SETTINGS
@given(close=prices, n=st.integers(2, 30))
def test_rsi_stays_within_0_and_100(close: pd.Series, n: int) -> None:
    rsi = ind.rsi_wilder(close, n).rsi.dropna()
    assert ((rsi >= 0) & (rsi <= 100)).all()
    assert len(rsi) == max(0, len(close) - n)


@SETTINGS
@given(value=PRICE, length=st.integers(16, 100))
def test_rsi_of_flat_prices_is_50(value: float, length: int) -> None:
    assert (ind.rsi_wilder(series([value] * length), 14).rsi.dropna() == 50.0).all()


@SETTINGS
@given(close=prices)
def test_max_drawdown_is_between_minus_one_and_zero(close: pd.Series) -> None:
    dd = rm.max_drawdown(close)
    assert dd is not None
    assert -1.0 <= dd.max_drawdown <= 0.0
    assert dd.peak_date <= dd.trough_date and dd.peak_value >= dd.trough_value
    assert ((dd.underwater >= -1.0) & (dd.underwater <= 0.0)).all()


@SETTINGS
@given(values=st.lists(PRICE, min_size=2, max_size=200))
def test_max_drawdown_of_rising_series_is_zero(values: list[float]) -> None:
    dd = rm.max_drawdown(series(sorted(values)))
    assert dd is not None and dd.max_drawdown == 0.0


@SETTINGS
@given(close=prices)
def test_volatility_is_never_negative(close: pd.Series) -> None:
    vol = ind.period_volatility(close)
    if len(close) < 3:
        assert vol is None
    else:
        assert vol is not None and vol >= 0 and math.isfinite(vol)
    rolling = ind.rolling_volatility(close, 2).dropna()
    assert (rolling >= 0).all()


@SETTINGS
@given(close=prices)
def test_macd_histogram_is_line_minus_signal(close: pd.Series) -> None:
    m = ind.macd(close).dropna()
    assert np.allclose(m["histogram"], m["line"] - m["signal"])


@SETTINGS
@given(returns=st.lists(st.floats(-0.5, 0.5, allow_nan=False), min_size=20, max_size=300))
def test_cvar_is_at_least_var(returns: list[float]) -> None:
    res = rm.historical_var(pd.Series(returns), 0.95)
    if res is not None:
        assert res.cvar >= res.var - 1e-12
