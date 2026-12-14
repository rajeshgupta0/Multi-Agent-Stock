"""Indicator verification against INDEPENDENT references:
1. the module's SMA example,
2. hand-computed EMA/RSI/MACD on tests/fixtures/technical/alternating_30.csv (arithmetic in
   the fixture's comment, computed with exact fractions outside the app code),
3. the `ta` library (test-only dependency) on a long synthetic series, after warm-up,
4. `statistics.stdev` for historical volatility.
"""

from __future__ import annotations

import math
import statistics
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import ta

from app.agents.technical import indicators as ind

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "technical" / "alternating_30.csv"


@pytest.fixture
def alt30() -> pd.Series:
    return pd.read_csv(FIXTURE, comment="#")["close"].astype(float)


def random_walk(n: int = 800, seed: int = 7) -> pd.Series:
    """Synthetic positive price path (test input only)."""
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0003, 0.015, n)
    return pd.Series(100 * np.exp(np.cumsum(returns)))


# ------------------------------------------------------------------ 1. module example


def test_sma_module_example() -> None:
    s = ind.sma(pd.Series([100.0, 110, 120, 130, 140]), 5)
    assert s.iloc[-1] == 120.0
    assert s.iloc[:4].isna().all()  # first n-1 values undefined


# ------------------------------------------------------------------ 2. hand-computed


def test_sma_ema_hand_computed(alt30: pd.Series) -> None:
    assert ind.sma(alt30, 5).iloc[29] == pytest.approx(114.4, abs=1e-12)
    e12 = ind.ema(alt30, 12)
    assert e12.iloc[:11].isna().all()
    assert e12.iloc[11] == pytest.approx(103.5, abs=1e-12)  # SMA seed: 1242/12
    assert e12.iloc[12] == pytest.approx(103.88461538461539, abs=1e-12)  # 2/13*106 + 11/13*103.5
    assert e12.iloc[29] == pytest.approx(112.5594099321988, abs=1e-9)
    e26 = ind.ema(alt30, 26)
    assert e26.iloc[25] == pytest.approx(107.0, abs=1e-12)  # 2782/26
    assert e26.iloc[29] == pytest.approx(109.00764336963087, abs=1e-9)


def test_macd_hand_computed(alt30: pd.Series) -> None:
    m = ind.macd(alt30)
    assert m["line"].iloc[:25].isna().all()
    assert m["line"].iloc[25] == pytest.approx(3.5564720356211925, abs=1e-9)
    assert m["line"].iloc[29] == pytest.approx(3.5517665625679267, abs=1e-9)
    assert m["signal"].isna().all()  # needs 34 closes, has 30


def test_rsi_hand_computed(alt30: pd.Series) -> None:
    r = ind.rsi_wilder(alt30, 14).rsi
    assert r.iloc[:14].isna().all()
    assert r.iloc[14] == pytest.approx(100 - 100 / 3, abs=1e-9)  # RS = 1 / 0.5
    assert r.iloc[15] == pytest.approx(69.76744186046511, abs=1e-9)
    assert r.iloc[16] == pytest.approx(66.43952299829643, abs=1e-9)
    assert r.iloc[29] == pytest.approx(68.81904753078875, abs=1e-9)


def test_rsi_edge_cases() -> None:
    rising = pd.Series([float(x) for x in range(1, 31)])
    assert ind.rsi_wilder(rising, 14).rsi.iloc[-1] == 100.0  # avg_loss = 0
    flat = pd.Series([50.0] * 30)
    res = ind.rsi_wilder(flat, 14)
    assert res.rsi.iloc[-1] == 50.0 and res.flat_points == 16
    short = ind.rsi_wilder(pd.Series([1.0] * 14), 14)
    assert short.rsi.isna().all()  # needs 15 closes


# ------------------------------------------------------------------ 3. cross-check with `ta`

WARMUP = 500  # compare after the seeding differences have decayed


@pytest.mark.parametrize("n", [5, 20, 50, 200])
def test_sma_matches_ta(n: int) -> None:
    close = random_walk()
    ours = ind.sma(close, n)
    ref = ta.trend.SMAIndicator(close, window=n, fillna=False).sma_indicator()
    np.testing.assert_allclose(ours.iloc[n - 1 :], ref.iloc[n - 1 :], atol=1e-9)


@pytest.mark.parametrize("n", [12, 20, 26, 50])
def test_ema_matches_ta_after_warmup(n: int) -> None:
    close = random_walk()
    ours = ind.ema(close, n)
    ref = ta.trend.EMAIndicator(close, window=n, fillna=False).ema_indicator()
    np.testing.assert_allclose(ours.iloc[WARMUP:], ref.iloc[WARMUP:], atol=1e-6)


def test_rsi_matches_ta_after_warmup() -> None:
    close = random_walk()
    ours = ind.rsi_wilder(close, 14).rsi
    ref = ta.momentum.RSIIndicator(close, window=14, fillna=False).rsi()
    np.testing.assert_allclose(ours.iloc[WARMUP:], ref.iloc[WARMUP:], atol=1e-6)


def test_macd_matches_ta_after_warmup() -> None:
    close = random_walk()
    ours = ind.macd(close, 12, 26, 9)
    ref = ta.trend.MACD(close, window_slow=26, window_fast=12, window_sign=9, fillna=False)
    np.testing.assert_allclose(ours["line"].iloc[WARMUP:], ref.macd().iloc[WARMUP:], atol=1e-6)
    np.testing.assert_allclose(
        ours["signal"].iloc[WARMUP:], ref.macd_signal().iloc[WARMUP:], atol=1e-6
    )
    np.testing.assert_allclose(
        ours["histogram"].iloc[WARMUP:], ref.macd_diff().iloc[WARMUP:], atol=1e-6
    )


# ------------------------------------------------------------------ 4. volatility


def test_volatility_matches_statistics_stdev() -> None:
    close = random_walk(300)
    rets = [math.log(close.iloc[i] / close.iloc[i - 1]) for i in range(1, len(close))]
    expected_20 = statistics.stdev(rets[-20:]) * math.sqrt(252) * 100
    assert ind.rolling_volatility(close, 20).iloc[-1] == pytest.approx(expected_20, rel=1e-9)
    assert ind.rolling_volatility(close, 20).iloc[:20].isna().all()  # needs 21 closes
    expected_full = statistics.stdev(rets) * math.sqrt(252) * 100
    assert ind.period_volatility(close) == pytest.approx(expected_full, rel=1e-9)
    assert ind.period_volatility(pd.Series([1.0, 2.0])) is None


# ------------------------------------------------------------------ crossovers & trend


def test_histogram_crossovers() -> None:
    hist = pd.Series([np.nan, -1.0, -0.5, 0.0, 0.3, 0.2, -0.1, -0.2, 0.4])
    xs = ind.histogram_crossovers(hist)
    assert [(c.position, c.kind) for c in xs] == [(4, "bullish"), (6, "bearish"), (8, "bullish")]


def test_trend_classification() -> None:
    up = pd.Series([100 + i * 0.5 for i in range(60)])
    t = ind.classify_trend(up)
    assert t is not None and t.classification == "upward" and t.window == 50 and t.slope > 0
    down = pd.Series([200 - i * 0.5 for i in range(60)])
    assert ind.classify_trend(down).classification == "downward"  # type: ignore[union-attr]
    # Rising overall but the last close dips below the 50-day mean: mixed.
    mixed = pd.Series([100 + i * 0.5 for i in range(59)] + [100.0])
    assert ind.classify_trend(mixed).classification == "mixed"  # type: ignore[union-attr]


def test_trend_fallback_and_insufficient() -> None:
    t = ind.classify_trend(pd.Series([100 + i for i in range(30)], dtype=float))
    assert t is not None and t.window == 20 and t.short_window == 5 and t.note
    assert ind.classify_trend(pd.Series([1.0] * 19)) is None
