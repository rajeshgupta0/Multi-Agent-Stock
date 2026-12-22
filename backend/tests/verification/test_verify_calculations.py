"""Agents vs independent plain-loop reference calculations on real stored data
(tests/fixtures/verification). See scripts/verify_calculations.py and
docs/verification-report.md."""

from __future__ import annotations

from scripts.verify_calculations import (
    ABS_TOL,
    ref_ema_series,
    ref_max_drawdown,
    ref_rsi,
    ref_sma,
    verify,
)


async def test_every_metric_matches_the_reference_within_tolerance() -> None:
    rows, fixtures = await verify()
    assert {fx.key for fx in fixtures} == {"NSE:INFY", "NASDAQ:AAPL"}
    for fx in fixtures:
        assert "REAL market data" in fx.meta["label"]
        assert fx.meta["source"] and fx.meta["source_url"] and fx.meta["retrieved_at"]["prices"]
    failed = [(r.security, r.metric, r.agent_value, r.reference) for r in rows if not r.passed]
    assert not failed, failed
    names = {r.metric for r in rows}
    for wanted in (
        "SMA 5",
        "SMA 20",
        "SMA 50",
        "EMA 26",
        "MACD signal (9)",
        "MACD histogram",
        "SMA 5 of 100, 110, 120, 130, 140",
        "Drawdown 1000 to 800 (%)",
        "EMA 12",
        "RSI 14 (Wilder)",
        "MACD line (12,26)",
        "HV 20d (% ann.)",
        "Max drawdown (%)",
        "P/E",
        "P/B",
        "ROE (%)",
    ):
        assert wanted in names
    # Most checks must be real numeric comparisons, not "unavailable in both".
    numeric = [r for r in rows if r.diff is not None]
    assert len(numeric) == len(rows)  # nothing is skipped as unavailable
    assert len(numeric) >= 36 and max(r.diff or 0 for r in numeric) <= ABS_TOL


def test_reference_helpers_on_hand_checked_values() -> None:
    assert ref_sma([1, 2, 3, 4], 2) == 3.5 and ref_sma([1.0], 2) is None
    # EMA(3): seed mean(1,2,3)=2 at index 2; then alpha=0.5: 0.5*4 + 0.5*2 = 3.
    assert ref_ema_series([1.0, 2.0, 3.0, 4.0], 3) == [None, None, 2.0, 3.0]
    assert ref_rsi([1.0] * 20) == 50.0 and ref_rsi([float(i) for i in range(1, 20)]) == 100.0
    assert ref_max_drawdown([100.0, 50.0, 120.0, 60.0]) == -50.0
