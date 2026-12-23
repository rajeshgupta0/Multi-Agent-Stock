"""OHLCV validation pipeline (pure pandas). Policy: docs/calculations.md → "Data validation".

`validate_ohlcv(df)` returns `(clean_df, ValidationReport)`. It never invents, interpolates or
forward-fills prices. Problems are flagged on the row and summarised in the report; only rows
with an unparseable date or an exact duplicate are dropped.

clean_df columns: date (datetime.date), open, high, low, close, [adj_close], volume (Int64),
flags (list[str]), usable (bool: may be used for indicator calculations).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from typing import Any, cast
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

REQUIRED_COLUMNS = ("date", "open", "high", "low", "close", "volume")
PRICE_COLUMNS = ("open", "high", "low", "close")
OPTIONAL_PRICE_COLUMNS = ("adj_close",)

# Flags
MISSING_CLOSE = "missing_close"
MISSING_OPEN = "missing_open"
MISSING_HIGH = "missing_high"
MISSING_LOW = "missing_low"
MISSING_VOLUME = "missing_volume"
DUPLICATE_CONFLICT = "duplicate_conflict"
INCONSISTENT_OHLC = "inconsistent_ohlc"
NON_POSITIVE_PRICE = "non_positive_price"
NEGATIVE_VOLUME = "negative_volume"
EXTREME_MOVE = "extreme_move"

# Flags that make a row unusable for indicator calculations.
BLOCKING_FLAGS = frozenset({MISSING_CLOSE, NON_POSITIVE_PRICE})


@dataclass(frozen=True)
class ValidationConfig:
    ohlc_tolerance: float = 0.005  # open/close may sit 0.5% outside [low, high]
    extreme_move_threshold: float = 0.40  # |daily return| above this is flagged
    max_gap_business_days: int = 5  # report gaps with MORE missing business days than this
    min_quality_for_use: int = 50
    min_valid_rows: int = 1


# ------------------------------------------------------------------ report models


class DuplicateEntry(BaseModel):
    date: date
    count: int
    kind: str  # "identical" | "conflict"


class InconsistentEntry(BaseModel):
    date: date
    # high_below_low | open_outside_range | close_outside_range | non_positive_price |
    # negative_volume
    issue: str


class ExtremeMove(BaseModel):
    date: date
    previous_close: float
    close: float
    return_pct: float


class Gap(BaseModel):
    start: date  # last bar before the gap
    end: date  # first bar after the gap
    missing_business_days: int


class InvalidDate(BaseModel):
    row: int
    value: str


class Usability(BaseModel):
    usable: bool
    reason: str


class ValidationReport(BaseModel):
    total_rows: int
    valid_rows: int
    missing_columns: list[str] = Field(default_factory=list)
    invalid_dates: list[InvalidDate] = Field(default_factory=list)
    was_unsorted: bool = False
    duplicates: list[DuplicateEntry] = Field(default_factory=list)
    missing: dict[str, list[date]] = Field(default_factory=dict)
    inconsistent: list[InconsistentEntry] = Field(default_factory=list)
    extreme_moves: list[ExtremeMove] = Field(default_factory=list)
    gaps: list[Gap] = Field(default_factory=list)
    quality_score: int
    is_usable: Usability


# ------------------------------------------------------------------ helpers


def _to_local_date(value: Any, tz: ZoneInfo | None) -> date | None:
    """Parse one value to a trading date. Aware timestamps are converted to the exchange's
    local time zone first, then the time zone is dropped."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if type(value) is date:  # already a plain date (datetime is handled below)
        return value
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    if ts.tzinfo is not None:
        ts = ts.tz_convert(tz) if tz is not None else ts.tz_convert("UTC")
    day: date = ts.date()  # annotated: some pandas-stubs versions type this as Any
    return day


def _empty_clean() -> pd.DataFrame:
    return pd.DataFrame(columns=[*REQUIRED_COLUMNS, "flags", "usable"])


def _unusable(report_kwargs: dict[str, Any], reason: str) -> tuple[pd.DataFrame, ValidationReport]:
    return _empty_clean(), ValidationReport(
        **report_kwargs, quality_score=0, is_usable=Usability(usable=False, reason=reason)
    )


# ------------------------------------------------------------------ pipeline


def validate_ohlcv(
    raw: pd.DataFrame,
    *,
    exchange_tz: str | None = None,
    interval: str = "1d",
    config: ValidationConfig | None = None,
) -> tuple[pd.DataFrame, ValidationReport]:
    cfg = config or ValidationConfig()
    tz = ZoneInfo(exchange_tz) if exchange_tz else None
    df = raw.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    total_rows = len(df)

    # 1. Schema -------------------------------------------------------------
    missing_columns = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_columns:
        return _unusable(
            {"total_rows": total_rows, "valid_rows": 0, "missing_columns": missing_columns},
            f"missing required columns: {', '.join(missing_columns)}",
        )
    if total_rows == 0:
        return _unusable({"total_rows": 0, "valid_rows": 0}, "no rows")

    for col in (*PRICE_COLUMNS, "volume", *[c for c in OPTIONAL_PRICE_COLUMNS if c in df.columns]):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    parsed = [_to_local_date(v, tz) for v in df["date"].tolist()]
    invalid = [
        InvalidDate(row=i, value=str(v))
        for i, (v, p) in enumerate(zip(df["date"].tolist(), parsed, strict=True))
        if p is None
    ]
    df["date"] = parsed
    df["_order"] = range(len(df))
    df = df[df["date"].notna()].copy()
    if "retrieved_at" in df.columns:
        df["retrieved_at"] = pd.to_datetime(df["retrieved_at"], errors="coerce", utc=True)

    # 2. Sort ---------------------------------------------------------------
    dates_in_order = list(df["date"])
    was_unsorted = dates_in_order != sorted(dates_in_order)
    df = df.sort_values(["date", "_order"], kind="mergesort").reset_index(drop=True)

    # 3. Duplicates ---------------------------------------------------------
    value_cols = [c for c in (*PRICE_COLUMNS, *OPTIONAL_PRICE_COLUMNS, "volume") if c in df.columns]
    duplicates: list[DuplicateEntry] = []
    conflict_dates: set[date] = set()
    keep_index: list[int] = []
    for key, group in df.groupby("date", sort=True):
        d = cast(date, key)
        if len(group) == 1:
            keep_index.append(int(group.index[0]))
            continue
        identical = len(group[value_cols].drop_duplicates()) == 1
        if identical:
            duplicates.append(DuplicateEntry(date=d, count=len(group), kind="identical"))
            keep_index.append(int(group.index[0]))
        else:
            duplicates.append(DuplicateEntry(date=d, count=len(group), kind="conflict"))
            conflict_dates.add(d)
            # Keep the last-retrieved row (or the last in input order without retrieved_at).
            if "retrieved_at" in group.columns and group["retrieved_at"].notna().any():
                chosen = group.sort_values(["retrieved_at", "_order"]).index[-1]
            else:
                chosen = group.sort_values("_order").index[-1]
            keep_index.append(int(chosen))
    df = df.loc[sorted(keep_index)].reset_index(drop=True)
    dates: list[date] = [cast(date, d) for d in df["date"].tolist()]

    flags: list[list[str]] = [[] for _ in range(len(df))]
    for i, d in enumerate(dates):
        if d in conflict_dates:
            flags[i].append(DUPLICATE_CONFLICT)

    # 4. Missing values (never filled) --------------------------------------
    missing: dict[str, list[date]] = {}
    flag_for = {
        "close": MISSING_CLOSE,
        "open": MISSING_OPEN,
        "high": MISSING_HIGH,
        "low": MISSING_LOW,
        "volume": MISSING_VOLUME,
    }
    for col, flag in flag_for.items():
        mask = df[col].isna()
        if mask.any():
            positions = [int(i) for i in df.index[mask]]
            missing[col] = [dates[i] for i in positions]
            for i in positions:
                flags[i].append(flag)

    # 5. Consistency --------------------------------------------------------
    inconsistent: list[InconsistentEntry] = []
    tol = cfg.ohlc_tolerance
    for idx in df.index:
        row = df.loc[idx]
        o, h, low, c, v = row["open"], row["high"], row["low"], row["close"], row["volume"]
        issues: list[str] = []
        prices = [p for p in (o, h, low, c) if not pd.isna(p)]
        if any(p <= 0 for p in prices):
            issues.append(NON_POSITIVE_PRICE)
        if not pd.isna(h) and not pd.isna(low):
            if h < low:
                issues.append("high_below_low")
            else:
                lo_bound, hi_bound = low * (1 - tol), h * (1 + tol)
                if not pd.isna(o) and not (lo_bound <= o <= hi_bound):
                    issues.append("open_outside_range")
                if not pd.isna(c) and not (lo_bound <= c <= hi_bound):
                    issues.append("close_outside_range")
        if not pd.isna(v) and v < 0:
            issues.append(NEGATIVE_VOLUME)
            df.at[idx, "volume"] = np.nan  # a negative volume is not a volume; never kept
        for issue in issues:
            inconsistent.append(InconsistentEntry(date=dates[int(idx)], issue=issue))
        if any(
            x in issues for x in ("high_below_low", "open_outside_range", "close_outside_range")
        ):
            flags[idx].append(INCONSISTENT_OHLC)
        if NON_POSITIVE_PRICE in issues:
            flags[idx].append(NON_POSITIVE_PRICE)
        if NEGATIVE_VOLUME in issues:
            flags[idx].append(NEGATIVE_VOLUME)

    # 6. Extreme moves (flag, never remove) ---------------------------------
    extreme_moves: list[ExtremeMove] = []
    prev_close: float | None = None
    closes: list[float] = [float(x) for x in df["close"].tolist()]  # NaN where missing
    for i, close in enumerate(closes):
        if math.isnan(close) or NON_POSITIVE_PRICE in flags[i]:
            continue
        if prev_close is not None:
            ret = close / prev_close - 1
            if abs(ret) > cfg.extreme_move_threshold:
                flags[i].append(EXTREME_MOVE)
                extreme_moves.append(
                    ExtremeMove(
                        date=dates[i],
                        previous_close=prev_close,
                        close=close,
                        return_pct=round(ret * 100, 4),
                    )
                )
        prev_close = close

    # 7. Gaps (reported, never filled) --------------------------------------
    gaps: list[Gap] = []
    if interval == "1d" and len(df) > 1:
        for prev, cur in pairwise(dates):
            missing_bdays = int(np.busday_count(prev, cur)) - 1  # business days strictly between
            if missing_bdays > cfg.max_gap_business_days:
                gaps.append(Gap(start=prev, end=cur, missing_business_days=missing_bdays))

    # 8. Score & usability --------------------------------------------------
    df["volume"] = df["volume"].round().astype("Int64")
    df["flags"] = [sorted(set(f)) for f in flags]
    df["usable"] = [not (set(f) & BLOCKING_FLAGS) for f in df["flags"]]
    kept = len(df)
    valid_rows = int(
        sum(1 for f in df["flags"] if not (set(f) & (BLOCKING_FLAGS | {INCONSISTENT_OHLC})))
    )

    weights = {
        MISSING_CLOSE: 1.0,
        NON_POSITIVE_PRICE: 1.0,
        INCONSISTENT_OHLC: 1.0,
        DUPLICATE_CONFLICT: 0.5,
        MISSING_OPEN: 0.25,
        MISSING_HIGH: 0.25,
        MISSING_LOW: 0.25,
        MISSING_VOLUME: 0.25,
        NEGATIVE_VOLUME: 0.25,
        EXTREME_MOVE: 0.25,
    }
    row_penalty = sum(min(1.0, sum(weights.get(f, 0.0) for f in fl)) for fl in df["flags"])
    row_penalty += len(invalid)  # dropped rows count fully against the score
    denominator = max(1, total_rows)
    score = 100.0 - 100.0 * row_penalty / denominator - min(20.0, 2.0 * len(gaps))
    quality_score = int(max(0, min(100, math.floor(score))))

    usable_rows = int(df["usable"].sum())
    if usable_rows < cfg.min_valid_rows:
        usability = Usability(usable=False, reason="no rows with a valid close price")
    elif quality_score < cfg.min_quality_for_use:
        usability = Usability(
            usable=False,
            reason=f"quality score {quality_score} is below {cfg.min_quality_for_use}",
        )
    else:
        usability = Usability(
            usable=True, reason=f"{usable_rows} of {kept} rows usable for calculations"
        )

    clean_cols = [
        "date",
        *PRICE_COLUMNS,
        *[c for c in OPTIONAL_PRICE_COLUMNS if c in df.columns],
        "volume",
        "flags",
        "usable",
    ]
    report = ValidationReport(
        total_rows=total_rows,
        valid_rows=valid_rows,
        invalid_dates=invalid,
        was_unsorted=was_unsorted,
        duplicates=duplicates,
        missing=missing,
        inconsistent=inconsistent,
        extreme_moves=extreme_moves,
        gaps=gaps,
        quality_score=quality_score,
        is_usable=usability,
    )
    return df[clean_cols].reset_index(drop=True), report
