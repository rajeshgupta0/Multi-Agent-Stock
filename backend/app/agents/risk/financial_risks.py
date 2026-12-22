"""Financial risks (Module 6, C): five rule-based checks with evidence.

Data comes from the Module 2 annual statements (newest first) and, where a statement line is
missing, from the Fundamental agent's per-period history. Every check states what it used.

Status of each risk:
- "identified"      at least one of its checks fired;
- "not_identified"  nothing fired and at least one check could be evaluated (the reason lists
                    any check that could not be evaluated);
- "cannot_confirm"  no check could be evaluated because the data is missing. Never assumed.

Thresholds are in RiskConfig and documented in docs/calculations.md -> "Risk metrics".
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from app.agents.fundamental.schemas import (
    CompanyFundamentals,
    FundamentalOutput,
    StatementSet,
)
from app.agents.risk.schemas import FinancialRisk, RiskConfig, RiskEvidence, Severity

StatementKind = Literal["income", "balance", "cashflow"]
State = Literal["fired", "clear", "unknown"]
SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}

# history-row fallbacks: statement line -> Fundamental history metric of the same quantity
HISTORY_FALLBACK = {
    "total_revenue": "total_revenue",
    "net_income": "net_income",
    "free_cash_flow": "free_cash_flow",
}

UNAVAILABLE_REASON = "Fundamental analysis unavailable; financial risks could not be assessed."


def _period(d: date) -> str:
    return f"FY ending {d.isoformat()}"


@dataclass
class Point:
    period_end: date
    value: float
    source: str | None
    retrieved_at: datetime | None

    def evidence(self, metric: str, value: float | None = None) -> RiskEvidence:
        v = self.value if value is None else value
        return RiskEvidence(
            metric=metric,
            value=round(v, 6),
            period=_period(self.period_end),
            source=self.source,
            retrieved_at=self.retrieved_at,
        )


@dataclass
class Check:
    state: State
    detail: str
    severity: Severity = "medium"
    evidence: list[RiskEvidence] = field(default_factory=list)


class FinData:
    """Annual series by name, newest first, with provenance per value."""

    def __init__(self, statements: CompanyFundamentals | None, f: FundamentalOutput | None):
        self.statements = statements
        self.f = f if f is not None and f.status != "failed" else None
        self.f_source, self.f_retrieved = None, None
        if self.f is not None and self.f.provenance:
            p = self.f.provenance[-1]
            self.f_source, self.f_retrieved = p.source, p.retrieved_at

    @property
    def available(self) -> bool:
        return self.statements is not None or self.f is not None

    def _set(self, kind: StatementKind) -> StatementSet | None:
        if self.statements is None:
            return None
        s: StatementSet = getattr(self.statements, f"{kind}_annual")
        return s if s.available else None

    def series(self, kind: StatementKind, key: str) -> list[Point]:
        """Consecutive non-missing values from the newest period (a gap stops the series, so
        comparisons are always between adjacent fiscal years)."""
        sset = self._set(kind)
        out: list[Point] = []
        if sset is not None:
            src = sset.provenance.source if sset.provenance else None
            ret = sset.provenance.retrieved_at if sset.provenance else None
            for p in sset.periods:
                v = p.items.get(key)
                if v is None:
                    break
                out.append(Point(p.fiscal_period_end, float(v), src, ret))
        if not out and key in HISTORY_FALLBACK and self.f is not None:
            row = next((r for r in self.f.history if r.metric == HISTORY_FALLBACK[key]), None)
            for hp in row.values if row else []:
                if hp.value is None:
                    break
                out.append(Point(hp.period_end, float(hp.value), self.f_source, self.f_retrieved))
        return out

    def ratio_series(self, kind: StatementKind, num: str, den: str) -> list[Point]:
        """num / den per period, both from the same statement and period."""
        a, b = self.series(kind, num), self.series(kind, den)
        out: list[Point] = []
        for x, y in zip(a, b, strict=False):
            if x.period_end != y.period_end or y.value == 0:
                break
            out.append(Point(x.period_end, x.value / y.value, x.source, x.retrieved_at))
        return out

    def history_series(self, metric: str) -> list[Point]:
        if self.f is None:
            return []
        row = next((r for r in self.f.history if r.metric == metric), None)
        out: list[Point] = []
        for hp in row.values if row else []:
            if hp.value is None:
                break
            out.append(Point(hp.period_end, float(hp.value), self.f_source, self.f_retrieved))
        return out


def _consecutive(points: list[Point], n: int, rising: bool) -> bool:
    """True when the newest n+1 values move strictly in one direction n times in a row."""
    vals = [p.value for p in points[: n + 1]]
    pairs = list(itertools.pairwise(vals))  # (newer, older)
    return len(pairs) == n and all((a > b) if rising else (a < b) for a, b in pairs)


def _combine(rid: str, name: str, checks: list[Check], no_data_reason: str) -> FinancialRisk:
    fired = [c for c in checks if c.state == "fired"]
    known = [c for c in checks if c.state != "unknown"]
    unknown = [c for c in checks if c.state == "unknown"]
    evidence = [e for c in checks for e in c.evidence]
    if fired:
        severity = max((c.severity for c in fired), key=lambda s: SEVERITY_RANK[s])
        reason = " ".join(c.detail for c in fired)
        return FinancialRisk(
            id=rid,
            name=name,
            status="identified",
            severity=severity,
            reason=reason,
            evidence=evidence,
        )
    if known:
        reason = " ".join(c.detail for c in known)
        if unknown:
            reason += " Not checked: " + "; ".join(c.detail for c in unknown) + "."
        return FinancialRisk(
            id=rid, name=name, status="not_identified", reason=reason, evidence=evidence
        )
    reason = no_data_reason + " " + "; ".join(c.detail for c in unknown) + "."
    return FinancialRisk(id=rid, name=name, status="cannot_confirm", reason=reason.strip())


def _pct(v: float) -> str:
    return f"{v * 100:.1f}%"


# ------------------------------------------------------------------ the five rules


def increasing_debt(d: FinData, cfg: RiskConfig) -> FinancialRisk:
    checks: list[Check] = []
    debt = d.series("balance", "total_debt")
    if len(debt) >= 3:
        rose = _consecutive(debt, 2, rising=True)
        checks.append(
            Check(
                "fired" if rose else "clear",
                (
                    f"Total debt rose year over year in each of the last 2 periods "
                    f"(to {_period(debt[0].period_end)})."
                    if rose
                    else "Total debt did not rise in each of the last 2 periods."
                ),
                "medium",
                [p.evidence("total_debt") for p in debt[:3]],
            )
        )
    else:
        checks.append(
            Check("unknown", f"total debt is available for {len(debt)} annual period(s), 3 needed")
        )
    de = d.ratio_series("balance", "total_debt", "total_equity")
    equity = d.series("balance", "total_equity")
    if de and equity and equity[0].value > 0:
        v = de[0].value
        high = v > cfg.debt_to_equity_high
        checks.append(
            Check(
                "fired" if high else "clear",
                f"Debt-to-equity is {v:.2f} ({'above' if high else 'not above'} the "
                f"{cfg.debt_to_equity_high:.2f} threshold).",
                "high" if v > 2 * cfg.debt_to_equity_high else "medium",
                [de[0].evidence("debt_to_equity")],
            )
        )
    else:
        m = d.f.metric("debt_to_equity") if d.f else None
        if m is not None and m.status == "ok" and m.value is not None:
            high = m.value > cfg.debt_to_equity_high
            checks.append(
                Check(
                    "fired" if high else "clear",
                    f"Debt-to-equity is {m.value:.2f} ({'above' if high else 'not above'} the "
                    f"{cfg.debt_to_equity_high:.2f} threshold).",
                    "high" if m.value > 2 * cfg.debt_to_equity_high else "medium",
                    [
                        RiskEvidence(
                            metric="debt_to_equity",
                            value=m.value,
                            period=m.period,
                            source=d.f_source,
                            retrieved_at=d.f_retrieved,
                        )
                    ],
                )
            )
        else:
            checks.append(
                Check("unknown", "debt-to-equity not available (debt or positive equity missing)")
            )
    return _combine("increasing_debt", "Increasing debt", checks, _no_data(d))


def declining_revenue_or_profitability(d: FinData, cfg: RiskConfig) -> FinancialRisk:
    checks: list[Check] = []
    rev = d.series("income", "total_revenue")
    if len(rev) >= 2:
        g = rev[0].value / rev[1].value - 1 if rev[1].value else None
        if g is None:
            checks.append(Check("unknown", "previous revenue is zero"))
        else:
            checks.append(
                Check(
                    "fired" if g < 0 else "clear",
                    f"Revenue changed {_pct(g)} year over year ({_period(rev[0].period_end)}).",
                    "medium",
                    [rev[0].evidence("total_revenue"), rev[1].evidence("total_revenue")],
                )
            )
    else:
        checks.append(
            Check("unknown", f"revenue available for {len(rev)} annual period(s), 2 needed")
        )
    for label, num in (("Operating margin", "operating_income"), ("Net margin", "net_income")):
        m = d.ratio_series("income", num, "total_revenue")
        if not m:  # no statements: the Fundamental agent's margin history (percent -> fraction)
            hist = d.history_series(label.lower().replace(" ", "_"))
            m = [Point(p.period_end, p.value / 100, p.source, p.retrieved_at) for p in hist]
        if len(m) >= 3:
            down = _consecutive(m, 2, rising=False)
            checks.append(
                Check(
                    "fired" if down else "clear",
                    f"{label} {'declined in each of the last 2 periods' if down else 'did not decline in each of the last 2 periods'}"
                    f" ({', '.join(_pct(p.value) for p in m[:3])}, newest first).",
                    "medium",
                    [p.evidence(label.lower().replace(" ", "_")) for p in m[:3]],
                )
            )
        else:
            checks.append(
                Check(
                    "unknown", f"{label.lower()} available for {len(m)} annual period(s), 3 needed"
                )
            )
    risk = _combine(
        "declining_revenue_profitability", "Declining revenue or profitability", checks, _no_data(d)
    )
    fired = sum(1 for c in checks if c.state == "fired")
    if risk.status == "identified" and fired >= 2:
        risk.severity = "high"
    return risk


def reduced_cash_flow(d: FinData, cfg: RiskConfig) -> FinancialRisk:
    checks: list[Check] = []
    ocf = d.series("cashflow", "operating_cash_flow")
    if len(ocf) >= 2:
        down = ocf[0].value < ocf[1].value
        checks.append(
            Check(
                "fired" if down else "clear",
                f"Operating cash flow {'fell' if down else 'did not fall'} year over year "
                f"({_period(ocf[0].period_end)}).",
                "medium",
                [ocf[0].evidence("operating_cash_flow"), ocf[1].evidence("operating_cash_flow")],
            )
        )
    else:
        when = _period(ocf[0].period_end) if ocf else "the latest period"
        checks.append(
            Check(
                "unknown",
                f"operating cash flow not available for the year before {when}"
                if ocf
                else "operating cash flow not available",
            )
        )
    fcf = d.series("cashflow", "free_cash_flow")
    if not fcf:
        capex = d.series("cashflow", "capital_expenditure")
        if ocf and capex and ocf[0].period_end == capex[0].period_end:
            fcf = [
                Point(
                    ocf[0].period_end,
                    ocf[0].value - abs(capex[0].value),
                    ocf[0].source,
                    ocf[0].retrieved_at,
                )
            ]
    if fcf:
        neg = fcf[0].value < 0
        checks.append(
            Check(
                "fired" if neg else "clear",
                f"Free cash flow was {'negative' if neg else 'not negative'} in "
                f"{_period(fcf[0].period_end)}.",
                "medium",
                [fcf[0].evidence("free_cash_flow")],
            )
        )
    else:
        checks.append(Check("unknown", "free cash flow not available"))
    risk = _combine("reduced_cash_flow", "Reduced cash flow", checks, _no_data(d))
    if risk.status == "identified" and all(c.state == "fired" for c in checks):
        risk.severity = "high"
    return risk


def weak_financial_stability(d: FinData, cfg: RiskConfig) -> FinancialRisk:
    checks: list[Check] = []
    cr = d.ratio_series("balance", "current_assets", "current_liabilities") or d.history_series(
        "current_ratio"
    )
    if cr:
        low = cr[0].value < 1
        checks.append(
            Check(
                "fired" if low else "clear",
                f"Current ratio is {cr[0].value:.2f} ({'below' if low else 'not below'} 1).",
                "medium",
                [cr[0].evidence("current_ratio")],
            )
        )
    else:
        checks.append(Check("unknown", "current ratio not available"))
    op = d.series("income", "operating_income")
    ie = d.series("income", "interest_expense")
    ic_hist = d.history_series("interest_coverage")
    cov: float | None = None
    if op and ie and op[0].period_end == ie[0].period_end and ie[0].value != 0:
        cov = op[0].value / abs(ie[0].value)
    elif ic_hist:
        op = ic_hist
        cov = ic_hist[0].value
    if cov is not None:
        low = cov < cfg.interest_coverage_low
        checks.append(
            Check(
                "fired" if low else "clear",
                f"Interest coverage is {cov:.2f} ({'below' if low else 'not below'} the "
                f"{cfg.interest_coverage_low:.2f} threshold).",
                "high" if cov < 1 else "medium",
                [op[0].evidence("interest_coverage", cov)],
            )
        )
    else:
        checks.append(
            Check("unknown", "interest coverage not available (interest expense not reported)")
        )
    eq = d.series("balance", "total_equity")
    if eq:
        neg = eq[0].value < 0
        checks.append(
            Check(
                "fired" if neg else "clear",
                f"Shareholders' equity is {'negative' if neg else 'positive'} "
                f"({_period(eq[0].period_end)}).",
                "high",
                [eq[0].evidence("total_equity")],
            )
        )
    else:
        checks.append(Check("unknown", "total equity not available"))
    return _combine("weak_financial_stability", "Weak financial stability", checks, _no_data(d))


def increasing_operating_expenses(d: FinData, cfg: RiskConfig) -> FinancialRisk:
    """Operating expenses = revenue - operating income (no SG&A line is mapped in Module 2).
    Identified when they grew faster than revenue in the latest year."""
    checks: list[Check] = []
    rev = d.series("income", "total_revenue")
    op = d.series("income", "operating_income")
    if (
        len(rev) >= 2
        and len(op) >= 2
        and [p.period_end for p in rev[:2]] == [p.period_end for p in op[:2]]
    ):
        opex0, opex1 = rev[0].value - op[0].value, rev[1].value - op[1].value
        if opex1 > 0 and rev[1].value > 0:
            g_opex, g_rev = opex0 / opex1 - 1, rev[0].value / rev[1].value - 1
            faster = g_opex > g_rev
            checks.append(
                Check(
                    "fired" if faster else "clear",
                    f"Operating expenses changed {_pct(g_opex)} against revenue {_pct(g_rev)} "
                    f"({_period(rev[0].period_end)}).",
                    "medium" if faster and g_rev < 0 else "low",
                    [
                        rev[0].evidence("operating_expenses", opex0),
                        rev[1].evidence("operating_expenses", opex1),
                        rev[0].evidence("total_revenue"),
                        rev[1].evidence("total_revenue"),
                    ],
                )
            )
        else:
            checks.append(Check("unknown", "operating expenses not positive in the earlier year"))
    else:
        checks.append(
            Check("unknown", "revenue and operating income needed for 2 matching annual periods")
        )
    return _combine(
        "increasing_operating_expenses", "Increasing operational expenses", checks, _no_data(d)
    )


def _no_data(d: FinData) -> str:
    return UNAVAILABLE_REASON if not d.available else "Not enough financial data:"


RULES = (
    increasing_debt,
    declining_revenue_or_profitability,
    reduced_cash_flow,
    weak_financial_stability,
    increasing_operating_expenses,
)


def financial_risks(
    statements: CompanyFundamentals | None, fundamental: FundamentalOutput | None, cfg: RiskConfig
) -> list[FinancialRisk]:
    d = FinData(statements, fundamental)
    if not d.available:
        names = {
            "increasing_debt": "Increasing debt",
            "declining_revenue_profitability": "Declining revenue or profitability",
            "reduced_cash_flow": "Reduced cash flow",
            "weak_financial_stability": "Weak financial stability",
            "increasing_operating_expenses": "Increasing operational expenses",
        }
        return [
            FinancialRisk(id=k, name=v, status="cannot_confirm", reason=UNAVAILABLE_REASON)
            for k, v in names.items()
        ]
    return [rule(d, cfg) for rule in RULES]
