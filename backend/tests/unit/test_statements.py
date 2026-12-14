"""Statement normalisation. Frames are SYNTHETIC test tables (labels as each provider names
them, made-up round numbers)."""

from __future__ import annotations

from datetime import date

import pandas as pd

from app.services.statements import CANONICAL_ITEMS, FCF_FORMULA, normalise_statement

NAN = float("nan")


def frame(rows: dict[str, list[float]], periods: list[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=periods).T


def test_yfinance_income_labels_map_to_canonical_keys() -> None:
    f = frame(
        {
            "Total Revenue": [1000.0, 900.0],
            "Cost Of Revenue": [600.0, 550.0],
            "Gross Profit": [400.0, 350.0],
            "Net Income": [120.0, 100.0],
            "Diluted EPS": [1.2, 1.0],
            "Tax Provision": [30.0, NAN],
        },
        ["2025-03-31", "2024-03-31"],
    )
    [latest, older] = normalise_statement(f, "yfinance", "income")
    assert latest.fiscal_period_end == date(2025, 3, 31)  # newest first
    assert latest.items["total_revenue"] == 1000.0
    assert latest.items["cost_of_revenue"] == 600.0
    assert latest.items["net_income"] == 120.0
    assert latest.items["eps_diluted"] == 1.2
    assert latest.items["income_tax"] == 30.0
    # NaN stays null and is listed — never filled from another period.
    assert older.items["income_tax"] is None
    assert "income_tax" in older.unavailable_items
    assert set(latest.items) == set(CANONICAL_ITEMS["income"])
    assert "ebitda" in latest.unavailable_items  # not in the source at all


def test_fmp_and_sec_vocabularies() -> None:
    fmp = frame(
        {"totalAssets": [500.0], "totalLiabilities": [300.0], "totalStockholdersEquity": [200.0]},
        ["2025-12-31"],
    )
    [p] = normalise_statement(fmp, "fmp", "balance")
    assert (p.items["total_assets"], p.items["total_liabilities"], p.items["total_equity"]) == (
        500.0,
        300.0,
        200.0,
    )
    sec = frame(
        {
            "NetCashProvidedByUsedInOperatingActivities": [800.0],
            "PaymentsToAcquirePropertyPlantAndEquipment": [200.0],
        },
        ["2025-09-30"],
    )
    [c] = normalise_statement(sec, "sec_edgar", "cashflow")
    # SEC reports capex as a positive payment; normalised to an outflow (negative) and flagged.
    assert c.items["capital_expenditure"] == -200.0
    assert "sign_flipped:capital_expenditure" in c.validation_flags


def test_free_cash_flow_is_derived_and_labelled() -> None:
    f = frame({"Operating Cash Flow": [800.0], "Capital Expenditure": [-200.0]}, ["2025-03-31"])
    [p] = normalise_statement(f, "yfinance", "cashflow")
    assert p.items["free_cash_flow"] == 600.0
    assert p.derived_items == {"free_cash_flow": {"derived": True, "formula": FCF_FORMULA}}
    assert "free_cash_flow" not in p.unavailable_items


def test_reported_free_cash_flow_is_not_overwritten() -> None:
    f = frame(
        {
            "Operating Cash Flow": [800.0],
            "Capital Expenditure": [-200.0],
            "Free Cash Flow": [590.0],
        },
        ["2025-03-31"],
    )
    [p] = normalise_statement(f, "yfinance", "cashflow")
    assert p.items["free_cash_flow"] == 590.0 and p.derived_items == {}


def test_free_cash_flow_not_derived_without_inputs() -> None:
    f = frame({"Operating Cash Flow": [800.0]}, ["2025-03-31"])
    [p] = normalise_statement(f, "yfinance", "cashflow")
    assert p.items["free_cash_flow"] is None and "free_cash_flow" in p.unavailable_items


def test_balance_identity_check() -> None:
    ok = frame(
        {
            "Total Assets": [1000.0],
            "Total Liabilities Net Minority Interest": [600.0],
            "Total Equity Gross Minority Interest": [395.0],  # 0.5% off: within tolerance
        },
        ["2025-03-31"],
    )
    assert (
        "balance_identity_mismatch"
        not in normalise_statement(ok, "yfinance", "balance")[0].validation_flags
    )
    bad = ok.copy()
    bad.loc["Total Equity Gross Minority Interest"] = 300.0  # 10% off
    assert (
        "balance_identity_mismatch"
        in normalise_statement(bad, "yfinance", "balance")[0].validation_flags
    )
    partial = ok.drop(index="Total Liabilities Net Minority Interest")
    assert (
        "balance_identity_unchecked"
        in normalise_statement(partial, "yfinance", "balance")[0].validation_flags
    )


def test_sign_anomalies_flagged() -> None:
    f = frame({"Total Revenue": [-5.0]}, ["2025-03-31"])
    assert (
        "sign_anomaly:total_revenue"
        in normalise_statement(f, "yfinance", "income")[0].validation_flags
    )
    cf = frame({"Capital Expenditure": [50.0], "Cash Dividends Paid": [10.0]}, ["2025-03-31"])
    flags = normalise_statement(cf, "yfinance", "cashflow")[0].validation_flags
    assert {"sign_anomaly:capital_expenditure", "sign_anomaly:dividends_paid"} <= set(flags)


def test_empty_periods_are_dropped_and_unknown_provider_uses_all_vocabularies() -> None:
    f = frame(
        {"Total Revenue": [100.0, NAN], "Unrelated Label": [1.0, 2.0]}, ["2025-03-31", "2024-03-31"]
    )
    periods = normalise_statement(f, "yfinance", "income")
    assert [p.fiscal_period_end for p in periods] == [date(2025, 3, 31)]
    [p] = normalise_statement(
        frame({"revenue": [7.0]}, ["2025-03-31"]), "some-new-provider", "income"
    )
    assert p.items["total_revenue"] == 7.0
