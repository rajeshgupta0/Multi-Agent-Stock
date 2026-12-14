"""OHLCV validation pipeline, driven by the SYNTHETIC fixtures in tests/fixtures/ohlcv/."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from app.validation.ohlcv import ValidationConfig, validate_ohlcv

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ohlcv"


def load(name: str) -> pd.DataFrame:
    return pd.read_csv(FIXTURES / name, comment="#")


def flags_on(clean: pd.DataFrame, d: date) -> list[str]:
    row = clean[clean["date"] == d]
    assert len(row) == 1
    flags: list[str] = row.iloc[0]["flags"]
    return flags


def test_clean_series_scores_100() -> None:
    clean, report = validate_ohlcv(load("clean.csv"))
    assert report.total_rows == report.valid_rows == 10
    assert report.quality_score == 100
    assert report.is_usable.usable
    assert not (report.duplicates or report.missing or report.inconsistent or report.gaps)
    assert all(f == [] for f in clean["flags"])
    assert clean["date"].iloc[0] == date(2026, 1, 5)
    assert isinstance(clean["date"].iloc[0], date)


def test_duplicates_identical_and_conflicting() -> None:
    clean, report = validate_ohlcv(load("duplicates.csv"))
    kinds = {d.date: (d.kind, d.count) for d in report.duplicates}
    assert kinds == {date(2026, 1, 6): ("identical", 2), date(2026, 1, 7): ("conflict", 2)}
    assert len(clean) == 4  # one row per date
    # Conflict: the LAST-RETRIEVED row wins (close 103.0 retrieved on the 21st), and is flagged.
    jan7 = clean[clean["date"] == date(2026, 1, 7)].iloc[0]
    assert jan7["close"] == 103.0
    assert "duplicate_conflict" in jan7["flags"]
    assert flags_on(clean, date(2026, 1, 6)) == []
    assert report.quality_score < 100


def test_conflict_without_retrieved_at_keeps_last_in_input_order() -> None:
    df = load("duplicates.csv").drop(columns=["retrieved_at"])
    clean, _ = validate_ohlcv(df)
    assert clean[clean["date"] == date(2026, 1, 7)].iloc[0]["close"] == 103.5


def test_missing_values_are_flagged_never_filled() -> None:
    clean, report = validate_ohlcv(load("missing_values.csv"))
    assert report.missing == {
        "close": [date(2026, 1, 6)],
        "high": [date(2026, 1, 7)],
        "volume": [date(2026, 1, 8)],
    }
    jan6 = clean[clean["date"] == date(2026, 1, 6)].iloc[0]
    assert pd.isna(jan6["close"])  # not forward-filled
    assert "missing_close" in jan6["flags"] and not jan6["usable"]
    jan7 = clean[clean["date"] == date(2026, 1, 7)].iloc[0]
    assert pd.isna(jan7["high"]) and "missing_high" in jan7["flags"] and jan7["usable"]
    jan8 = clean[clean["date"] == date(2026, 1, 8)].iloc[0]
    assert pd.isna(jan8["volume"]) and "missing_volume" in jan8["flags"]
    assert report.valid_rows == 4  # only the missing-close row is not valid
    assert len(clean) == 5


def test_inconsistencies() -> None:
    clean, report = validate_ohlcv(load("inconsistent.csv"))
    issues = {(e.date, e.issue) for e in report.inconsistent}
    assert (date(2026, 1, 6), "high_below_low") in issues
    assert (date(2026, 1, 7), "close_outside_range") in issues
    assert (date(2026, 1, 9), "negative_volume") in issues
    assert (date(2026, 1, 12), "non_positive_price") in issues
    # 104.4 vs high 104.0 is within the 0.5% tolerance -> not flagged.
    assert flags_on(clean, date(2026, 1, 8)) == []
    assert "inconsistent_ohlc" in flags_on(clean, date(2026, 1, 6))
    assert "inconsistent_ohlc" in flags_on(clean, date(2026, 1, 7))
    # Negative volume is removed (null) and flagged, prices kept.
    jan9 = clean[clean["date"] == date(2026, 1, 9)].iloc[0]
    assert pd.isna(jan9["volume"]) and "negative_volume" in jan9["flags"]
    jan12 = clean[clean["date"] == date(2026, 1, 12)].iloc[0]
    assert "non_positive_price" in jan12["flags"] and not jan12["usable"]


def test_tolerance_is_configurable() -> None:
    clean, _ = validate_ohlcv(load("inconsistent.csv"), config=ValidationConfig(ohlc_tolerance=0.0))
    assert "inconsistent_ohlc" in flags_on(clean, date(2026, 1, 8))


def test_unsorted_input_is_sorted_and_reported() -> None:
    clean, report = validate_ohlcv(load("unsorted.csv"))
    assert report.was_unsorted
    assert list(clean["date"]) == [date(2026, 1, d) for d in (5, 6, 7, 8)]
    _, sorted_report = validate_ohlcv(load("clean.csv"))
    assert not sorted_report.was_unsorted


def test_gap_detection_reports_but_does_not_invent_bars() -> None:
    clean, report = validate_ohlcv(load("gap.csv"))
    assert len(clean) == 5
    assert [(g.start, g.end, g.missing_business_days) for g in report.gaps] == [
        (date(2026, 1, 6), date(2026, 1, 21), 10)
    ]
    assert report.quality_score == 98  # -2 per reported gap
    # Weekly data is not checked for business-day gaps.
    _, weekly = validate_ohlcv(load("gap.csv"), interval="1wk")
    assert weekly.gaps == []


def test_extreme_move_flagged_not_removed() -> None:
    clean, report = validate_ohlcv(load("extreme_move.csv"))
    assert len(clean) == 3
    [move] = report.extreme_moves
    assert move.date == date(2026, 1, 6) and move.return_pct == pytest.approx(60.0)
    assert "extreme_move" in flags_on(clean, date(2026, 1, 6))
    assert flags_on(clean, date(2026, 1, 7)) == []


def test_invalid_dates_reported_and_dropped() -> None:
    clean, report = validate_ohlcv(load("bad_dates.csv"))
    assert [(d.row, d.value) for d in report.invalid_dates] == [(1, "not-a-date")]
    assert len(clean) == 2
    assert report.quality_score == 66  # 1 of 3 rows lost


def test_missing_columns_make_data_unusable() -> None:
    _, report = validate_ohlcv(load("clean.csv").drop(columns=["close", "volume"]))
    assert report.missing_columns == ["close", "volume"]
    assert not report.is_usable.usable and "missing required columns" in report.is_usable.reason


def test_empty_input() -> None:
    _, report = validate_ohlcv(
        pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
    )
    assert report.total_rows == 0 and not report.is_usable.usable


def test_quality_score_and_usability_threshold() -> None:
    df = load("missing_values.csv")
    df["close"] = float("nan")  # every close missing
    _, report = validate_ohlcv(df)
    assert report.quality_score == 0
    assert not report.is_usable.usable
    assert report.is_usable.reason == "no rows with a valid close price"


def test_timezone_aware_dates_use_exchange_local_date() -> None:
    # 2026-01-05 22:00 UTC is already 2026-01-06 03:30 in India.
    df = pd.DataFrame(
        {
            "date": ["2026-01-05T22:00:00+00:00"],
            "open": [1.0],
            "high": [1.0],
            "low": [1.0],
            "close": [1.0],
            "volume": [1],
        }
    )
    clean, _ = validate_ohlcv(df, exchange_tz="Asia/Kolkata")
    assert clean["date"].iloc[0] == date(2026, 1, 6)
    clean_ny, _ = validate_ohlcv(df, exchange_tz="America/New_York")
    assert clean_ny["date"].iloc[0] == date(2026, 1, 5)
