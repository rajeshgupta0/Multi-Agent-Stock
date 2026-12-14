"""Financial statement normalisation: provider labels → canonical keys.

Rules (docs/calculations.md → "Financial statements"):
- Missing items stay null and are listed in `unavailable_items`; nothing is guessed.
- Values are absolute numbers in the reporting currency (unit "absolute", scale 1).
- Cash-flow sign convention: outflows negative. When a source reports an outflow as a positive
  "payments" figure (SEC `PaymentsToAcquire…`), its sign is flipped and a validation flag
  records it.
- The only derived item is free_cash_flow = operating_cash_flow + capital_expenditure (capex is
  negative, i.e. OCF - |CapEx|). It is computed only when the source has no free cash flow and
  both inputs exist, and it is labelled `derived` with its formula.
- Validation: balance sheet identity (assets ≈ liabilities + equity within 1%) and sign checks.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import pandas as pd

StatementType = Literal["income", "balance", "cashflow"]

CANONICAL_ITEMS: dict[StatementType, tuple[str, ...]] = {
    "income": (
        "total_revenue",
        "cost_of_revenue",
        "gross_profit",
        "operating_income",
        "ebitda",
        "interest_expense",
        "pretax_income",
        "income_tax",
        "net_income",
        "eps_basic",
        "eps_diluted",
        "shares_diluted",
    ),
    "balance": (
        "total_assets",
        "total_liabilities",
        "total_equity",
        "current_assets",
        "current_liabilities",
        "cash_and_equivalents",
        "total_debt",
        "long_term_debt",
        "short_term_debt",
        "inventory",
        "receivables",
    ),
    "cashflow": (
        "operating_cash_flow",
        "capital_expenditure",
        "free_cash_flow",
        "investing_cash_flow",
        "financing_cash_flow",
        "dividends_paid",
    ),
}

# (label, sign) candidates per canonical key, in order of preference. sign=-1 flips a positive
# "payments" figure into an outflow-negative value.
Labels = dict[str, list[tuple[str, int]]]

LABEL_MAPS: dict[str, dict[StatementType, Labels]] = {
    "yfinance": {
        "income": {
            "total_revenue": [("Total Revenue", 1), ("Operating Revenue", 1)],
            "cost_of_revenue": [("Cost Of Revenue", 1), ("Reconciled Cost Of Revenue", 1)],
            "gross_profit": [("Gross Profit", 1)],
            "operating_income": [
                ("Operating Income", 1),
                ("Total Operating Income As Reported", 1),
            ],
            "ebitda": [("EBITDA", 1), ("Normalized EBITDA", 1)],
            "interest_expense": [("Interest Expense", 1), ("Interest Expense Non Operating", 1)],
            "pretax_income": [("Pretax Income", 1)],
            "income_tax": [("Tax Provision", 1)],
            "net_income": [("Net Income", 1), ("Net Income Common Stockholders", 1)],
            "eps_basic": [("Basic EPS", 1)],
            "eps_diluted": [("Diluted EPS", 1)],
            "shares_diluted": [("Diluted Average Shares", 1)],
        },
        "balance": {
            "total_assets": [("Total Assets", 1)],
            "total_liabilities": [("Total Liabilities Net Minority Interest", 1)],
            "total_equity": [
                ("Total Equity Gross Minority Interest", 1),
                ("Stockholders Equity", 1),
            ],
            "current_assets": [("Current Assets", 1)],
            "current_liabilities": [("Current Liabilities", 1)],
            "cash_and_equivalents": [("Cash And Cash Equivalents", 1)],
            "total_debt": [("Total Debt", 1)],
            "long_term_debt": [("Long Term Debt", 1)],
            "short_term_debt": [("Current Debt", 1)],
            "inventory": [("Inventory", 1)],
            "receivables": [("Receivables", 1), ("Accounts Receivable", 1)],
        },
        "cashflow": {
            "operating_cash_flow": [("Operating Cash Flow", 1)],
            "capital_expenditure": [("Capital Expenditure", 1)],
            "free_cash_flow": [("Free Cash Flow", 1)],
            "investing_cash_flow": [("Investing Cash Flow", 1)],
            "financing_cash_flow": [("Financing Cash Flow", 1)],
            "dividends_paid": [("Cash Dividends Paid", 1), ("Common Stock Dividend Paid", 1)],
        },
    },
    "fmp": {
        "income": {
            "total_revenue": [("revenue", 1)],
            "cost_of_revenue": [("costOfRevenue", 1)],
            "gross_profit": [("grossProfit", 1)],
            "operating_income": [("operatingIncome", 1)],
            "ebitda": [("ebitda", 1)],
            "interest_expense": [("interestExpense", 1)],
            "pretax_income": [("incomeBeforeTax", 1)],
            "income_tax": [("incomeTaxExpense", 1)],
            "net_income": [("netIncome", 1)],
            "eps_basic": [("eps", 1)],
            "eps_diluted": [("epsDiluted", 1), ("epsdiluted", 1)],
            "shares_diluted": [("weightedAverageShsOutDil", 1)],
        },
        "balance": {
            "total_assets": [("totalAssets", 1)],
            "total_liabilities": [("totalLiabilities", 1)],
            "total_equity": [("totalEquity", 1), ("totalStockholdersEquity", 1)],
            "current_assets": [("totalCurrentAssets", 1)],
            "current_liabilities": [("totalCurrentLiabilities", 1)],
            "cash_and_equivalents": [("cashAndCashEquivalents", 1)],
            "total_debt": [("totalDebt", 1)],
            "long_term_debt": [("longTermDebt", 1)],
            "short_term_debt": [("shortTermDebt", 1)],
            "inventory": [("inventory", 1)],
            "receivables": [("netReceivables", 1), ("accountsReceivables", 1)],
        },
        "cashflow": {
            "operating_cash_flow": [
                ("operatingCashFlow", 1),
                ("netCashProvidedByOperatingActivities", 1),
            ],
            "capital_expenditure": [("capitalExpenditure", 1)],
            "free_cash_flow": [("freeCashFlow", 1)],
            "investing_cash_flow": [
                ("netCashProvidedByInvestingActivities", 1),
                ("netCashUsedForInvestingActivites", 1),
            ],
            "financing_cash_flow": [
                ("netCashProvidedByFinancingActivities", 1),
                ("netCashUsedProvidedByFinancingActivities", 1),
            ],
            "dividends_paid": [("dividendsPaid", 1), ("commonDividendsPaid", 1)],
        },
    },
    "sec_edgar": {
        "income": {
            "total_revenue": [
                ("Revenues", 1),
                ("RevenueFromContractWithCustomerExcludingAssessedTax", 1),
            ],
            "cost_of_revenue": [("CostOfRevenue", 1)],
            "gross_profit": [("GrossProfit", 1)],
            "operating_income": [("OperatingIncomeLoss", 1)],
            "net_income": [("NetIncomeLoss", 1)],
            "eps_basic": [("EarningsPerShareBasic", 1)],
            "eps_diluted": [("EarningsPerShareDiluted", 1)],
        },
        "balance": {
            "total_assets": [("Assets", 1)],
            "total_liabilities": [("Liabilities", 1)],
            "total_equity": [("StockholdersEquity", 1)],
            "current_assets": [("AssetsCurrent", 1)],
            "current_liabilities": [("LiabilitiesCurrent", 1)],
            "cash_and_equivalents": [("CashAndCashEquivalentsAtCarryingValue", 1)],
            "long_term_debt": [("LongTermDebtNoncurrent", 1)],
        },
        "cashflow": {
            "operating_cash_flow": [("NetCashProvidedByUsedInOperatingActivities", 1)],
            "capital_expenditure": [("PaymentsToAcquirePropertyPlantAndEquipment", -1)],
            "investing_cash_flow": [("NetCashProvidedByUsedInInvestingActivities", 1)],
            "financing_cash_flow": [("NetCashProvidedByUsedInFinancingActivities", 1)],
        },
    },
}

IDENTITY_TOLERANCE = 0.01  # assets ≈ liabilities + equity within 1%
FCF_FORMULA = (
    "operating_cash_flow + capital_expenditure (capital_expenditure is negative: OCF - |CapEx|)"
)

# Items that should never be negative / positive under our sign convention.
MUST_BE_NON_NEGATIVE: dict[StatementType, tuple[str, ...]] = {
    "income": ("total_revenue", "shares_diluted"),
    "balance": (
        "total_assets",
        "total_liabilities",
        "current_assets",
        "current_liabilities",
        "cash_and_equivalents",
        "total_debt",
        "long_term_debt",
        "short_term_debt",
        "inventory",
        "receivables",
    ),
    "cashflow": (),
}
MUST_BE_NON_POSITIVE: dict[StatementType, tuple[str, ...]] = {
    "income": (),
    "balance": (),
    "cashflow": ("capital_expenditure", "dividends_paid"),
}


@dataclass
class NormalisedPeriod:
    fiscal_period_end: date
    items: dict[str, float | None]
    unavailable_items: list[str]
    derived_items: dict[str, dict[str, Any]] = field(default_factory=dict)
    validation_flags: list[str] = field(default_factory=list)


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _labels_for(provider: str, statement: StatementType) -> Labels:
    if provider in LABEL_MAPS:
        return LABEL_MAPS[provider][statement]
    merged: Labels = {}
    for maps in LABEL_MAPS.values():  # unknown provider: try every known vocabulary
        for key, labels in maps[statement].items():
            merged.setdefault(key, []).extend(labels)
    return merged


def normalise_statement(
    frame: pd.DataFrame, provider: str, statement: StatementType
) -> list[NormalisedPeriod]:
    """frame: rows = provider line-item labels, columns = fiscal period end dates."""
    labels = _labels_for(provider, statement)
    index = {str(i).strip(): i for i in frame.index}
    periods: list[NormalisedPeriod] = []
    for col in frame.columns:
        try:
            period_end = pd.Timestamp(col).date()
        except (ValueError, TypeError):
            continue
        items: dict[str, float | None] = {}
        flags: list[str] = []
        for key in CANONICAL_ITEMS[statement]:
            value: float | None = None
            for label, sign in labels.get(key, []):
                if label in index:
                    raw = _num(frame.at[index[label], col])
                    if raw is not None:
                        value = raw * sign
                        if sign == -1 and raw != 0:
                            flags.append(f"sign_flipped:{key}")
                        break
            items[key] = value

        derived: dict[str, dict[str, Any]] = {}
        if statement == "cashflow" and items["free_cash_flow"] is None:
            ocf, capex = items["operating_cash_flow"], items["capital_expenditure"]
            if ocf is not None and capex is not None:
                items["free_cash_flow"] = ocf + capex
                derived["free_cash_flow"] = {"derived": True, "formula": FCF_FORMULA}

        flags.extend(validate_period(items, statement))
        periods.append(
            NormalisedPeriod(
                fiscal_period_end=period_end,
                items=items,
                unavailable_items=[k for k, v in items.items() if v is None],
                derived_items=derived,
                validation_flags=sorted(set(flags)),
            )
        )
    periods.sort(key=lambda p: p.fiscal_period_end, reverse=True)
    # Drop periods where the provider gave nothing at all for this statement.
    return [p for p in periods if len(p.unavailable_items) < len(CANONICAL_ITEMS[statement])]


def validate_period(items: dict[str, float | None], statement: StatementType) -> list[str]:
    flags: list[str] = []
    if statement == "balance":
        assets, liabilities, equity = (
            items["total_assets"],
            items["total_liabilities"],
            items["total_equity"],
        )
        if assets is None or liabilities is None or equity is None:
            flags.append("balance_identity_unchecked")
        elif assets == 0 or abs(assets - (liabilities + equity)) / abs(assets) > IDENTITY_TOLERANCE:
            flags.append("balance_identity_mismatch")
    for key in MUST_BE_NON_NEGATIVE[statement]:
        v = items.get(key)
        if v is not None and v < 0:
            flags.append(f"sign_anomaly:{key}")
    for key in MUST_BE_NON_POSITIVE[statement]:
        v = items.get(key)
        if v is not None and v > 0:
            flags.append(f"sign_anomaly:{key}")
    return flags
