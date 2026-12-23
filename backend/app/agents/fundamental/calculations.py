"""Fundamental metrics — pure functions, each returning a MetricValue with formula and inputs.

Conventions (docs/calculations.md → "Fundamental metrics"):
- Statement lists are newest first; `i` selects the period (0 = latest annual).
- Percentages are returned in percent units (12.5 means 12.5%). Ratios are plain multiples ("x").
- Values are rounded to 6 decimals for presentation only; inputs are reported unrounded.
- Nothing is guessed: a missing input gives value None with status and reason.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.agents.common.schemas import MetricStatus, MetricValue
from app.agents.fundamental.schemas import (
    CompanyFundamentals,
    FxConversion,
    StatementPeriodData,
)

PCT = "%"
RATIO = "x"
QUARTERS_FOR_TTM = 4
MIN_PERIODS_FOR_CAGR = 3
NOT_MEANINGFUL_NEGATIVE_EARNINGS = "not meaningful: negative earnings"


def _round(v: float) -> float:
    return round(v, 6)


def metric(
    name: str,
    value: float | None,
    unit: str,
    formula: str,
    inputs: dict[str, Any],
    period: str | None,
    status: MetricStatus = "ok",
    reason: str | None = None,
) -> MetricValue:
    if value is None and status == "ok":
        status = "unavailable"
    return MetricValue(
        name=name,
        value=_round(value) if value is not None else None,
        unit=unit,
        period=period,
        formula=formula,
        inputs=inputs,
        status=status,
        reason=reason,
    )


def missing(
    name: str,
    unit: str,
    formula: str,
    reason: str,
    period: str | None = None,
    status: MetricStatus = "unavailable",
    inputs: dict[str, Any] | None = None,
) -> MetricValue:
    return MetricValue(
        name=name,
        value=None,
        unit=unit,
        period=period,
        formula=formula,
        inputs=inputs or {},
        status=status,
        reason=reason,
    )


def label(p: StatementPeriodData) -> str:
    return f"FY ending {p.fiscal_period_end.isoformat()}"


def item(p: StatementPeriodData | None, key: str) -> float | None:
    if p is None:
        return None
    v = p.items.get(key)
    return None if v is None else float(v)


def at(periods: Sequence[StatementPeriodData], i: int) -> StatementPeriodData | None:
    return periods[i] if 0 <= i < len(periods) else None


def matching(
    periods: Sequence[StatementPeriodData], end: StatementPeriodData | None
) -> StatementPeriodData | None:
    """The period in `periods` with the same fiscal period end as `end`."""
    if end is None:
        return None
    return next((p for p in periods if p.fiscal_period_end == end.fiscal_period_end), None)


# ------------------------------------------------------------------ currency


@dataclass(frozen=True)
class CurrencyContext:
    price_currency: str
    statement_currency: str | None
    fx: FxConversion | None = None

    @property
    def consistent(self) -> bool:
        return (
            self.statement_currency is not None and self.statement_currency == self.price_currency
        )

    def problem(self) -> str | None:
        """Why per-share statement values cannot be compared with the price (None if they can)."""
        if self.consistent:
            return None
        if self.statement_currency is None:
            return "statement currency is unknown, so it cannot be compared with the price"
        if (
            self.fx is not None
            and self.fx.from_currency == self.statement_currency
            and self.fx.to_currency == self.price_currency
        ):
            return None
        return (
            f"price is in {self.price_currency} but statements are in "
            f"{self.statement_currency}; no FX conversion was supplied"
        )

    def to_price_currency(self, value: float) -> tuple[float, dict[str, Any]]:
        """Convert a statement-currency amount into the price currency (only when allowed)."""
        if self.consistent or self.fx is None:
            return value, {}
        return value * self.fx.rate, {
            "fx_rate": self.fx.rate,
            "fx_pair": f"{self.fx.from_currency}->{self.fx.to_currency}",
            "fx_source": self.fx.source,
            "fx_as_of": self.fx.as_of.isoformat(),
        }


# ------------------------------------------------------------------ growth


def growth(
    name: str, key: str, periods: Sequence[StatementPeriodData], i: int = 0, unit_label: str = ""
) -> MetricValue:
    """(X_t - X_{t-1}) / |X_{t-1}| x 100 between consecutive annual periods."""
    formula = f"({key}[t] - {key}[t-1]) / |{key}[t-1]| x 100"
    cur, prev = at(periods, i), at(periods, i + 1)
    if cur is None or prev is None:
        return missing(name, PCT, formula, "needs two annual periods", status="insufficient_data")
    a, b = item(cur, key), item(prev, key)
    period = f"{prev.fiscal_period_end.isoformat()} -> {cur.fiscal_period_end.isoformat()}"
    inputs = {f"{key}_t": a, f"{key}_t_minus_1": b}
    if a is None or b is None:
        return missing(
            name, PCT, formula, f"{key} not available for both periods", period, inputs=inputs
        )
    if b == 0:
        return missing(
            name, PCT, formula, f"{key} was zero in the prior period", period, inputs=inputs
        )
    return metric(name, (a - b) / abs(b) * 100, PCT, formula, inputs, period)


def revenue_growth_yoy(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    return growth("revenue_growth_yoy", "total_revenue", income, i)


def net_income_growth(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    return growth("net_income_growth", "net_income", income, i)


def eps_diluted_growth(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    return growth("eps_diluted_growth", "eps_diluted", income, i)


def revenue_cagr(income: Sequence[StatementPeriodData]) -> MetricValue:
    """(Revenue_last / Revenue_first)^(1/years) - 1, years = number of annual intervals."""
    name, formula = (
        "revenue_cagr",
        "(total_revenue[last] / total_revenue[first])^(1/years) - 1, x 100",
    )
    usable = [p for p in income if item(p, "total_revenue") is not None]
    if len(usable) < MIN_PERIODS_FOR_CAGR:
        return missing(
            name,
            PCT,
            formula,
            f"needs {MIN_PERIODS_FOR_CAGR} annual periods with revenue, has {len(usable)}",
            status="insufficient_data",
        )
    last, first = usable[0], usable[-1]
    years = len(usable) - 1
    r_last = item(last, "total_revenue") or 0.0  # both non-None: filtered above
    r_first = item(first, "total_revenue") or 0.0
    period = f"{first.fiscal_period_end.isoformat()} -> {last.fiscal_period_end.isoformat()}"
    inputs = {"revenue_first": r_first, "revenue_last": r_last, "years": years}
    if r_first <= 0 or r_last <= 0:
        return missing(
            name, PCT, formula, "not meaningful: revenue is zero or negative", period, inputs=inputs
        )
    return metric(name, ((r_last / r_first) ** (1 / years) - 1) * 100, PCT, formula, inputs, period)


def eps_diluted_latest(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    p = at(income, i)
    formula = "eps_diluted as reported"
    if p is None:
        return missing("eps_diluted", "per share", formula, "no annual income statement")
    v = item(p, "eps_diluted")
    return metric(
        "eps_diluted",
        v,
        "per share",
        formula,
        {"eps_diluted": v},
        label(p),
        reason=None if v is not None else "diluted EPS not reported",
    )


# ------------------------------------------------------------------ profitability


def margin(
    name: str, numerator: str, income: Sequence[StatementPeriodData], i: int = 0
) -> MetricValue:
    formula = f"{numerator} / total_revenue x 100"
    p = at(income, i)
    if p is None:
        return missing(name, PCT, formula, "no annual income statement")
    num, rev = item(p, numerator), item(p, "total_revenue")
    inputs: dict[str, Any] = {numerator: num, "total_revenue": rev}
    if num is None and numerator == "gross_profit":
        # Labelled alternative: gross profit from revenue and cost of revenue.
        cost = item(p, "cost_of_revenue")
        if rev is not None and cost is not None:
            formula = "(total_revenue - cost_of_revenue) / total_revenue x 100"
            num = rev - cost
            inputs = {"total_revenue": rev, "cost_of_revenue": cost}
    if num is None or rev is None:
        return missing(
            name,
            PCT,
            formula,
            f"{numerator} or total_revenue not available",
            label(p),
            inputs=inputs,
        )
    if rev <= 0:
        return missing(
            name,
            PCT,
            formula,
            "not meaningful: revenue is zero or negative",
            label(p),
            inputs=inputs,
        )
    return metric(name, num / rev * 100, PCT, formula, inputs, label(p))


def gross_margin(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    return margin("gross_margin", "gross_profit", income, i)


def operating_margin(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    return margin("operating_margin", "operating_income", income, i)


def net_margin(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    return margin("net_margin", "net_income", income, i)


def _return_on(
    name: str,
    base_key: str,
    base_label: str,
    income: Sequence[StatementPeriodData],
    balance: Sequence[StatementPeriodData],
    i: int,
) -> MetricValue:
    avg_formula = f"net_income / average({base_key}[t-1], {base_key}[t]) x 100"
    inc = at(income, i)
    if inc is None:
        return missing(name, PCT, avg_formula, "no annual income statement")
    closing = matching(balance, inc)
    if closing is None:
        return missing(
            name, PCT, avg_formula, "no balance sheet for the same fiscal year", label(inc)
        )
    ni, close_v = item(inc, "net_income"), item(closing, base_key)
    idx = list(balance).index(closing)
    opening = at(balance, idx + 1)
    open_v = item(opening, base_key)
    inputs: dict[str, Any] = {
        "net_income": ni,
        f"{base_key}_closing": close_v,
        f"{base_key}_opening": open_v,
    }
    if ni is None or close_v is None:
        return missing(
            name,
            PCT,
            avg_formula,
            f"net_income or {base_label} not available",
            label(inc),
            inputs=inputs,
        )
    if open_v is not None:
        base, formula, reason = (open_v + close_v) / 2, avg_formula, None
    else:
        base = close_v
        formula = f"net_income / {base_key}[t] x 100"
        reason = f"opening {base_label} not available; closing {base_label} used"
    if base <= 0:
        return missing(
            name,
            PCT,
            formula,
            f"not meaningful: average {base_label} is zero or negative",
            label(inc),
            status="invalid_input" if base_key == "total_equity" else "unavailable",
            inputs=inputs,
        )
    return metric(name, ni / base * 100, PCT, formula, inputs, label(inc), reason=reason)


def roe(
    income: Sequence[StatementPeriodData], balance: Sequence[StatementPeriodData], i: int = 0
) -> MetricValue:
    return _return_on("roe", "total_equity", "shareholders' equity", income, balance, i)


def roa(
    income: Sequence[StatementPeriodData], balance: Sequence[StatementPeriodData], i: int = 0
) -> MetricValue:
    return _return_on("roa", "total_assets", "total assets", income, balance, i)


# ------------------------------------------------------------------ valuation


def ttm_eps(
    income_quarterly: Sequence[StatementPeriodData], income_annual: Sequence[StatementPeriodData]
) -> tuple[float | None, str, dict[str, Any]]:
    """TTM diluted EPS = sum of the last 4 quarterly diluted EPS; else latest annual (labelled)."""
    quarters = list(income_quarterly[:QUARTERS_FOR_TTM])
    q_values = [item(q, "eps_diluted") for q in quarters]
    if len(quarters) == QUARTERS_FOR_TTM and all(v is not None for v in q_values):
        span = (quarters[0].fiscal_period_end - quarters[-1].fiscal_period_end).days
        if span <= 300:  # four consecutive quarters end within ~9 months of each other
            total = sum(v for v in q_values if v is not None)
            return (
                total,
                "TTM (sum of last 4 quarterly diluted EPS)",
                {
                    "quarters": [q.fiscal_period_end.isoformat() for q in quarters],
                    "quarterly_eps_diluted": q_values,
                },
            )
    annual = at(income_annual, 0)
    v = item(annual, "eps_diluted")
    if annual is not None and v is not None:
        return (
            v,
            f"latest annual diluted EPS ({label(annual)}; TTM not available)",
            {"annual_eps_diluted": v},
        )
    return None, "diluted EPS not available", {}


def estimated_eps(data: CompanyFundamentals) -> tuple[float | None, str, dict[str, Any]]:
    """Fallback when the provider reports no diluted EPS: latest annual net income / current
    shares outstanding. It ignores dilution and share-count changes, so it is always labelled."""
    annual = at(data.income_annual.periods, 0)
    income, shares = item(annual, "net_income"), _shares(data)
    if annual is None or income is None or shares is None:
        return None, "diluted EPS not available", {}
    return (
        income / shares,
        f"estimated basic EPS ({label(annual)} net income / current shares; "
        "diluted EPS not reported)",
        {"net_income": income, "shares_outstanding": shares},
    )


def pe_ratio(data: CompanyFundamentals, ccy: CurrencyContext) -> MetricValue:
    name, formula = "pe_ratio", "price / TTM diluted EPS"
    price = data.latest_price.value
    eps, basis, eps_inputs = ttm_eps(data.income_quarterly.periods, data.income_annual.periods)
    key = "eps_diluted"
    if eps is None:
        eps, basis, eps_inputs = estimated_eps(data)
        if eps is not None:
            key = "eps_estimated"
            formula = "price / (annual net_income / shares_outstanding)"
    inputs: dict[str, Any] = {"price": price, key: eps, "eps_basis": basis, **eps_inputs}
    if (problem := ccy.problem()) is not None:
        return missing(name, RATIO, formula, problem, status="invalid_input", inputs=inputs)
    if price is None:
        return missing(name, RATIO, formula, "latest price not available", inputs=inputs)
    if eps is None:
        return missing(name, RATIO, formula, "diluted EPS not available", inputs=inputs)
    if eps <= 0:
        return missing(name, RATIO, formula, NOT_MEANINGFUL_NEGATIVE_EARNINGS, basis, inputs=inputs)
    eps_conv, fx = ccy.to_price_currency(eps)
    inputs.update(fx)
    if fx:
        inputs[f"{key}_in_price_currency"] = eps_conv
    return metric(name, price / eps_conv, RATIO, formula, inputs, basis)


def _shares(data: CompanyFundamentals) -> float | None:
    if data.shares_outstanding is not None and data.shares_outstanding > 0:
        return data.shares_outstanding
    return None


def pb_ratio(data: CompanyFundamentals, ccy: CurrencyContext) -> MetricValue:
    name, formula = "pb_ratio", "price / (total_equity / shares_outstanding)"
    bal = at(data.balance_annual.periods, 0)
    price, shares = data.latest_price.value, _shares(data)
    equity = item(bal, "total_equity")
    inputs: dict[str, Any] = {"price": price, "total_equity": equity, "shares_outstanding": shares}
    period = label(bal) if bal else None
    if (problem := ccy.problem()) is not None:
        return missing(name, RATIO, formula, problem, period, status="invalid_input", inputs=inputs)
    if price is None or equity is None or shares is None:
        return missing(
            name,
            RATIO,
            formula,
            "price, total_equity or shares_outstanding not available",
            period,
            inputs=inputs,
        )
    if equity <= 0:
        return missing(
            name,
            RATIO,
            formula,
            "not meaningful: shareholders' equity is zero or negative",
            period,
            status="invalid_input",
            inputs=inputs,
        )
    bvps, fx = ccy.to_price_currency(equity / shares)
    inputs.update(fx)
    inputs["book_value_per_share"] = bvps
    return metric(name, price / bvps, RATIO, formula, inputs, period)


def market_cap(data: CompanyFundamentals) -> MetricValue:
    """Price x shares outstanding, in the price currency (no statement data involved)."""
    name, formula = "market_cap", "price x shares_outstanding"
    price, shares = data.latest_price.value, _shares(data)
    inputs = {"price": price, "shares_outstanding": shares}
    if price is None or shares is None:
        return missing(
            name,
            data.latest_price.currency,
            formula,
            "price or shares outstanding not available",
            inputs=inputs,
        )
    period = data.latest_price.date.isoformat() if data.latest_price.date else None
    return metric(name, price * shares, data.latest_price.currency, formula, inputs, period)


# ------------------------------------------------------------------ leverage & liquidity


def _total_debt(p: StatementPeriodData | None) -> tuple[float | None, str, dict[str, Any]]:
    debt = item(p, "total_debt")
    if debt is not None:
        return debt, "total_debt", {"total_debt": debt}
    lt, st = item(p, "long_term_debt"), item(p, "short_term_debt")
    if lt is not None and st is not None:
        return (
            lt + st,
            "(long_term_debt + short_term_debt)",
            {"long_term_debt": lt, "short_term_debt": st},
        )
    return None, "total_debt", {"total_debt": None}


def debt_to_equity(balance: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    name = "debt_to_equity"
    p = at(balance, i)
    if p is None:
        return missing(name, RATIO, "total_debt / total_equity", "no annual balance sheet")
    debt, debt_expr, inputs = _total_debt(p)
    equity = item(p, "total_equity")
    inputs["total_equity"] = equity
    formula = f"{debt_expr} / total_equity"
    if debt is None or equity is None:
        return missing(
            name, RATIO, formula, "debt or total_equity not available", label(p), inputs=inputs
        )
    if equity <= 0:
        return missing(
            name,
            RATIO,
            formula,
            "not meaningful: shareholders' equity is zero or negative",
            label(p),
            status="invalid_input",
            inputs=inputs,
        )
    return metric(name, debt / equity, RATIO, formula, inputs, label(p))


def current_ratio(balance: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    name, formula = "current_ratio", "current_assets / current_liabilities"
    p = at(balance, i)
    if p is None:
        return missing(name, RATIO, formula, "no annual balance sheet")
    ca, cl = item(p, "current_assets"), item(p, "current_liabilities")
    inputs = {"current_assets": ca, "current_liabilities": cl}
    if ca is None or cl is None:
        return missing(
            name,
            RATIO,
            formula,
            "current assets or liabilities not available",
            label(p),
            inputs=inputs,
        )
    if cl <= 0:
        return missing(
            name,
            RATIO,
            formula,
            "not meaningful: current liabilities are zero",
            label(p),
            inputs=inputs,
        )
    return metric(name, ca / cl, RATIO, formula, inputs, label(p))


def interest_coverage(income: Sequence[StatementPeriodData], i: int = 0) -> MetricValue:
    name, formula = "interest_coverage", "operating_income / |interest_expense|"
    p = at(income, i)
    if p is None:
        return missing(name, RATIO, formula, "no annual income statement")
    op, ie = item(p, "operating_income"), item(p, "interest_expense")
    inputs = {"operating_income": op, "interest_expense": ie}
    if op is None or ie is None:
        return missing(
            name,
            RATIO,
            formula,
            "operating income or interest expense not available",
            label(p),
            inputs=inputs,
        )
    if ie == 0:
        return missing(
            name,
            RATIO,
            formula,
            "not meaningful: no interest expense reported",
            label(p),
            inputs=inputs,
        )
    return metric(name, op / abs(ie), RATIO, formula, inputs, label(p))


def net_debt(
    balance: Sequence[StatementPeriodData], currency: str | None, i: int = 0
) -> MetricValue:
    name = "net_debt"
    unit = currency or "reported currency"
    p = at(balance, i)
    if p is None:
        return missing(name, unit, "total_debt - cash_and_equivalents", "no annual balance sheet")
    debt, debt_expr, inputs = _total_debt(p)
    cash = item(p, "cash_and_equivalents")
    inputs["cash_and_equivalents"] = cash
    formula = f"{debt_expr} - cash_and_equivalents"
    if debt is None or cash is None:
        return missing(name, unit, formula, "debt or cash not available", label(p), inputs=inputs)
    return metric(name, debt - cash, unit, formula, inputs, label(p))


# ------------------------------------------------------------------ cash flow


def _fcf(p: StatementPeriodData | None) -> tuple[float | None, str, dict[str, Any]]:
    fcf = item(p, "free_cash_flow")
    if fcf is not None:
        return fcf, "free_cash_flow as reported", {"free_cash_flow": fcf}
    ocf, capex = item(p, "operating_cash_flow"), item(p, "capital_expenditure")
    if ocf is not None and capex is not None:
        return (
            ocf + capex,
            "operating_cash_flow + capital_expenditure (capex negative)",
            {
                "operating_cash_flow": ocf,
                "capital_expenditure": capex,
            },
        )
    return None, "free_cash_flow", {"free_cash_flow": None}


def free_cash_flow(
    cashflow: Sequence[StatementPeriodData], currency: str | None, i: int = 0
) -> MetricValue:
    name, unit = "free_cash_flow", currency or "reported currency"
    p = at(cashflow, i)
    if p is None:
        return missing(
            name, unit, "operating_cash_flow + capital_expenditure", "no annual cash flow statement"
        )
    v, formula, inputs = _fcf(p)
    return metric(
        name,
        v,
        unit,
        formula,
        inputs,
        label(p),
        reason=None if v is not None else "free cash flow not available",
    )


def fcf_margin(
    cashflow: Sequence[StatementPeriodData], income: Sequence[StatementPeriodData], i: int = 0
) -> MetricValue:
    name = "fcf_margin"
    cf = at(cashflow, i)
    if cf is None:
        return missing(
            name, PCT, "free_cash_flow / total_revenue x 100", "no annual cash flow statement"
        )
    inc = matching(income, cf)
    v, fcf_formula, inputs = _fcf(cf)
    rev = item(inc, "total_revenue")
    inputs["total_revenue"] = rev
    formula = f"({fcf_formula}) / total_revenue x 100"
    if v is None or rev is None:
        return missing(
            name, PCT, formula, "free cash flow or revenue not available", label(cf), inputs=inputs
        )
    if rev <= 0:
        return missing(
            name,
            PCT,
            formula,
            "not meaningful: revenue is zero or negative",
            label(cf),
            inputs=inputs,
        )
    return metric(name, v / rev * 100, PCT, formula, inputs, label(cf))


def ocf_to_net_income(
    cashflow: Sequence[StatementPeriodData], income: Sequence[StatementPeriodData], i: int = 0
) -> MetricValue:
    name, formula = "ocf_to_net_income", "operating_cash_flow / net_income"
    cf = at(cashflow, i)
    if cf is None:
        return missing(name, RATIO, formula, "no annual cash flow statement")
    inc = matching(income, cf)
    ocf, ni = item(cf, "operating_cash_flow"), item(inc, "net_income")
    inputs = {"operating_cash_flow": ocf, "net_income": ni}
    if ocf is None or ni is None:
        return missing(
            name,
            RATIO,
            formula,
            "operating cash flow or net income not available",
            label(cf),
            inputs=inputs,
        )
    if ni <= 0:
        return missing(
            name, RATIO, formula, NOT_MEANINGFUL_NEGATIVE_EARNINGS, label(cf), inputs=inputs
        )
    return metric(name, ocf / ni, RATIO, formula, inputs, label(cf))


# ------------------------------------------------------------------ all metrics


def statement_currency(data: CompanyFundamentals) -> str | None:
    for s in (data.income_annual, data.balance_annual, data.cashflow_annual, data.income_quarterly):
        if s.reported_currency:
            return s.reported_currency.upper()
    return None


def compute_all(data: CompanyFundamentals, fx: FxConversion | None = None) -> list[MetricValue]:
    inc, bal, cf = (
        data.income_annual.periods,
        data.balance_annual.periods,
        data.cashflow_annual.periods,
    )
    stmt_ccy = statement_currency(data)
    ccy = CurrencyContext(data.latest_price.currency.upper(), stmt_ccy, fx)
    return [
        revenue_growth_yoy(inc),
        revenue_cagr(inc),
        net_income_growth(inc),
        eps_diluted_latest(inc),
        eps_diluted_growth(inc),
        gross_margin(inc),
        operating_margin(inc),
        net_margin(inc),
        roe(inc, bal),
        roa(inc, bal),
        pe_ratio(data, ccy),
        pb_ratio(data, ccy),
        market_cap(data),
        debt_to_equity(bal),
        current_ratio(bal),
        interest_coverage(inc),
        net_debt(bal, stmt_ccy),
        free_cash_flow(cf, stmt_ccy),
        fcf_margin(cf, inc),
        ocf_to_net_income(cf, inc),
    ]


# ------------------------------------------------------------------ per-period history

HistoryFn = Callable[[CompanyFundamentals, int], MetricValue]

# metric name -> (function for period i, higher_is_better or None for "plain change")
HISTORY_METRICS: dict[str, tuple[HistoryFn, bool | None]] = {
    "total_revenue": (
        lambda d, i: metric(
            "total_revenue",
            item(at(d.income_annual.periods, i), "total_revenue"),
            statement_currency(d) or "reported currency",
            "total_revenue as reported",
            {},
            None,
        ),
        True,
    ),
    "net_income": (
        lambda d, i: metric(
            "net_income",
            item(at(d.income_annual.periods, i), "net_income"),
            statement_currency(d) or "reported currency",
            "net_income as reported",
            {},
            None,
        ),
        True,
    ),
    "eps_diluted": (lambda d, i: eps_diluted_latest(d.income_annual.periods, i), True),
    "revenue_growth_yoy": (lambda d, i: revenue_growth_yoy(d.income_annual.periods, i), True),
    "gross_margin": (lambda d, i: gross_margin(d.income_annual.periods, i), True),
    "operating_margin": (lambda d, i: operating_margin(d.income_annual.periods, i), True),
    "net_margin": (lambda d, i: net_margin(d.income_annual.periods, i), True),
    "roe": (lambda d, i: roe(d.income_annual.periods, d.balance_annual.periods, i), True),
    "roa": (lambda d, i: roa(d.income_annual.periods, d.balance_annual.periods, i), True),
    "debt_to_equity": (lambda d, i: debt_to_equity(d.balance_annual.periods, i), False),
    "current_ratio": (lambda d, i: current_ratio(d.balance_annual.periods, i), True),
    "interest_coverage": (lambda d, i: interest_coverage(d.income_annual.periods, i), True),
    "free_cash_flow": (
        lambda d, i: free_cash_flow(d.cashflow_annual.periods, statement_currency(d), i),
        True,
    ),
    "fcf_margin": (
        lambda d, i: fcf_margin(d.cashflow_annual.periods, d.income_annual.periods, i),
        True,
    ),
    "ocf_to_net_income": (
        lambda d, i: ocf_to_net_income(d.cashflow_annual.periods, d.income_annual.periods, i),
        None,
    ),
}

# Peer comparison uses ratios that are comparable across companies of different size.
PEER_METRICS = (
    "pe_ratio",
    "pb_ratio",
    "gross_margin",
    "operating_margin",
    "net_margin",
    "roe",
    "debt_to_equity",
    "current_ratio",
    "revenue_growth_yoy",
)
