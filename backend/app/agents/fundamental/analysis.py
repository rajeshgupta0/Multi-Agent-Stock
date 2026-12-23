"""History table, peer comparison, rule-based findings, data gaps and template text.

Thresholds (docs/calculations.md → "Fundamental metrics"):
- Direction band: a relative change within ±2% is "stable".
- Peer position: within ±2% of the peer median is "in line". Needs ≥ 2 peers with data.
- Finding thresholds are listed in FINDING_THRESHOLDS.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence

from app.agents.common.schemas import DataGap, Finding, MetricValue
from app.agents.fundamental.calculations import (
    HISTORY_METRICS,
    NOT_MEANINGFUL_NEGATIVE_EARNINGS,
    PEER_METRICS,
    compute_all,
)
from app.agents.fundamental.schemas import (
    CompanyFundamentals,
    Direction,
    FundamentalInput,
    HistoryPoint,
    HistoryRow,
    PeerComparison,
    PeerRow,
    Position,
    StatementSet,
)

DIRECTION_BAND_PCT = 2.0
PEER_BAND_PCT = 2.0
MIN_PEERS = 2

FINDING_THRESHOLDS = {
    "consecutive_declines": 2,  # report a metric that declined in at least 2 consecutive years
    "high_debt_to_equity": 2.0,
    "low_current_ratio": 1.0,
    "low_interest_coverage": 1.5,
    "low_ocf_to_net_income": 0.8,
}

# Which statement list a history metric's period date comes from.
_HISTORY_SOURCE = {
    "debt_to_equity": "balance",
    "current_ratio": "balance",
    "free_cash_flow": "cashflow",
    "fcf_margin": "cashflow",
    "ocf_to_net_income": "cashflow",
}

_LABEL = {
    "total_revenue": "Revenue",
    "net_income": "Net income",
    "eps_diluted": "Diluted EPS",
    "revenue_growth_yoy": "Revenue growth",
    "revenue_cagr": "Revenue CAGR",
    "net_income_growth": "Net income growth",
    "eps_diluted_growth": "Diluted EPS growth",
    "gross_margin": "Gross margin",
    "operating_margin": "Operating margin",
    "net_margin": "Net margin",
    "roe": "Return on equity",
    "roa": "Return on assets",
    "pe_ratio": "P/E",
    "pb_ratio": "P/B",
    "market_cap": "Market cap",
    "debt_to_equity": "Debt-to-equity",
    "current_ratio": "Current ratio",
    "interest_coverage": "Interest coverage",
    "net_debt": "Net debt",
    "free_cash_flow": "Free cash flow",
    "fcf_margin": "Free cash flow margin",
    "ocf_to_net_income": "Operating cash flow to net income",
}


def metric_label(name: str) -> str:
    return _LABEL.get(name, name.replace("_", " "))


def relative_change(new: float | None, old: float | None) -> float | None:
    if new is None or old is None or old == 0:
        return None
    return (new - old) / abs(old) * 100


def direction_of(change_pct: float | None, higher_is_better: bool | None) -> Direction:
    if change_pct is None:
        return "n/a"
    if abs(change_pct) <= DIRECTION_BAND_PCT:
        return "stable"
    up = change_pct > 0
    if higher_is_better is False:
        up = not up
    return "improving" if up else "declining"


# ------------------------------------------------------------------ history


def _source(data: CompanyFundamentals, name: str) -> StatementSet:
    kind = _HISTORY_SOURCE.get(name, "income")
    return {
        "income": data.income_annual,
        "balance": data.balance_annual,
        "cashflow": data.cashflow_annual,
    }[kind]


def build_history(data: CompanyFundamentals) -> list[HistoryRow]:
    rows: list[HistoryRow] = []
    for name, (fn, higher_is_better) in HISTORY_METRICS.items():
        periods = _source(data, name).periods
        if not periods:
            continue
        points: list[HistoryPoint] = []
        unit = ""
        for i, p in enumerate(periods):
            m = fn(data, i)
            unit = unit or m.unit
            points.append(HistoryPoint(period_end=p.fiscal_period_end, value=m.value))
        change = relative_change(points[0].value, points[1].value) if len(points) > 1 else None
        rows.append(
            HistoryRow(
                metric=name,
                unit=unit,
                higher_is_better=higher_is_better,
                values=points,
                change_pct=round(change, 6) if change is not None else None,
                direction=direction_of(change, higher_is_better),
            )
        )
    return rows


def consecutive_changes(row: HistoryRow) -> tuple[Direction, int]:
    """How many consecutive years (from the latest) the metric kept moving the same way."""
    values = [p.value for p in row.values]
    streak_dir: Direction = "n/a"
    streak = 0
    for i in range(len(values) - 1):
        d = direction_of(relative_change(values[i], values[i + 1]), row.higher_is_better)
        if d in ("stable", "n/a"):
            break
        if streak == 0:
            streak_dir = d
        elif d != streak_dir:
            break
        streak += 1
    return streak_dir, streak


# ------------------------------------------------------------------ peers


def peer_comparison(
    inp: FundamentalInput, company_metrics: Sequence[MetricValue]
) -> PeerComparison | None:
    if not inp.peers:
        return None
    by_name = {m.name: m.value for m in company_metrics}
    rows: list[PeerRow] = []
    for peer in inp.peers:
        # Same rules; the rate is used only by a peer with the same currency pair.
        values = {m.name: m.value for m in compute_all(peer, inp.fx)}
        rows.append(
            PeerRow(
                symbol=peer.security.symbol,
                exchange=peer.security.exchange.value,
                name=peer.profile.name if peer.profile else None,
                metrics={k: values.get(k) for k in PEER_METRICS},
                provenance=peer.income_annual.provenance or peer.income_quarterly.provenance,
            )
        )
    medians: dict[str, float | None] = {}
    counts: dict[str, int] = {}
    position: dict[str, Position] = {}
    for key in PEER_METRICS:
        vals = [r.metrics[key] for r in rows if r.metrics.get(key) is not None]
        counts[key] = len(vals)
        med = (
            statistics.median(v for v in vals if v is not None) if len(vals) >= MIN_PEERS else None
        )
        medians[key] = round(med, 6) if med is not None else None
        own = by_name.get(key)
        if med is None or own is None:
            position[key] = "unavailable"
        else:
            rel = relative_change(own, med)
            if rel is None or abs(rel) <= PEER_BAND_PCT:
                position[key] = "in_line"
            else:
                position[key] = "above" if own > med else "below"
    enough = [k for k, c in counts.items() if c >= MIN_PEERS]
    note = None
    if not enough:
        note = (
            f"Fewer than {MIN_PEERS} peers have data for any ratio, so no peer comparison is shown."
        )
    elif len(enough) < len(PEER_METRICS):
        missing = [k for k in PEER_METRICS if k not in enough]
        note = f"Fewer than {MIN_PEERS} peers have data for: {', '.join(missing)}."
    return PeerComparison(
        basis=inp.peer_basis,
        peers=rows,
        peers_with_data=counts,
        company={k: by_name.get(k) for k in PEER_METRICS},
        peer_median=medians,
        position=position,
        note=note,
    )


# ------------------------------------------------------------------ gaps & warnings


_STATEMENTS = (
    ("income_annual", "annual income statement"),
    ("balance_annual", "annual balance sheet"),
    ("cashflow_annual", "annual cash flow statement"),
    ("income_quarterly", "quarterly income statement"),
    ("balance_quarterly", "quarterly balance sheet"),
    ("cashflow_quarterly", "quarterly cash flow statement"),
)


def data_gaps(data: CompanyFundamentals, metrics: Sequence[MetricValue]) -> list[DataGap]:
    gaps: list[DataGap] = []
    for attr, label in _STATEMENTS:
        s: StatementSet = getattr(data, attr)
        if not s.available or not s.periods:
            impact = (
                "TTM EPS falls back to the latest annual EPS"
                if attr == "income_quarterly"
                else "metrics based on it are not available"
                if attr.endswith("annual")
                else "not used for current metrics"
            )
            gaps.append(
                DataGap(field=attr, reason=s.reason or f"{label} not available", impact=impact)
            )
    if data.latest_price.value is None:
        gaps.append(
            DataGap(
                field="latest_price",
                reason="no recent close",
                impact="valuation ratios not available",
            )
        )
    if data.shares_outstanding is None:
        gaps.append(
            DataGap(
                field="shares_outstanding",
                reason="not available",
                impact="P/B and market cap not available",
            )
        )
    for m in metrics:
        if m.value is None and m.status != "ok":
            gaps.append(
                DataGap(
                    field=m.name,
                    reason=m.reason or m.status,
                    impact=f"{metric_label(m.name)} not shown",
                )
            )
    return gaps


def statement_warnings(data: CompanyFundamentals) -> list[str]:
    out: list[str] = []
    for attr, label in _STATEMENTS:
        s: StatementSet = getattr(data, attr)
        for p in s.periods:
            for flag in p.validation_flags:
                if flag == "balance_identity_mismatch":
                    out.append(
                        f"{label} for {p.fiscal_period_end.isoformat()}: assets differ from "
                        "liabilities + equity by more than 1% (balance-sheet identity check)."
                    )
                elif flag.startswith("sign_anomaly:"):
                    out.append(
                        f"{label} for {p.fiscal_period_end.isoformat()}: unexpected sign for {flag.split(':', 1)[1]}."
                    )
    return out


# ------------------------------------------------------------------ findings


def _value(metrics: Sequence[MetricValue], name: str) -> MetricValue | None:
    return next((m for m in metrics if m.name == name), None)


def _fmt(v: float, unit: str) -> str:
    if unit == "%":
        return f"{v:.2f}%"
    if unit == "x":
        return f"{v:.2f}x"
    if len(unit) == 3 and unit.isupper():  # a currency code
        return f"{unit} {v:,.0f}"
    return f"{v:,.2f}"


def build_findings(
    metrics: Sequence[MetricValue], history: Sequence[HistoryRow], peers: PeerComparison | None
) -> list[Finding]:
    findings: list[Finding] = []
    th = FINDING_THRESHOLDS

    growth = _value(metrics, "revenue_growth_yoy")
    if growth and growth.value is not None:
        d = (
            "positive"
            if growth.value > DIRECTION_BAND_PCT
            else "negative"
            if growth.value < -DIRECTION_BAND_PCT
            else "neutral"
        )
        verb = "grew" if growth.value > 0 else "fell" if growth.value < 0 else "was unchanged"
        findings.append(
            Finding(
                id="revenue_growth",
                title=f"Revenue {verb} {_fmt(abs(growth.value), '%')} year on year",
                detail=f"Latest annual revenue compared with the prior year ({growth.period}).",
                direction=d,  # type: ignore[arg-type]
                evidence=["revenue_growth_yoy"],
                confidence="high",
            )
        )

    for row in history:
        if row.metric not in (
            "net_margin",
            "operating_margin",
            "gross_margin",
            "roe",
            "revenue_growth_yoy",
            "debt_to_equity",
        ):
            continue
        d, n = consecutive_changes(row)
        if n >= th["consecutive_declines"] and d in ("improving", "declining"):
            verb = "improved" if d == "improving" else "declined"
            if row.metric == "debt_to_equity":
                verb = "fell" if d == "improving" else "rose"
            findings.append(
                Finding(
                    id=f"{row.metric}_streak",
                    title=f"{metric_label(row.metric)} {verb} for {n} consecutive years",
                    detail=(
                        f"Year-on-year changes beyond the ±{DIRECTION_BAND_PCT:g}% band in each of the "
                        f"last {n} annual periods."
                    ),
                    direction="positive" if d == "improving" else "negative",
                    evidence=[row.metric],
                    confidence="high",
                )
            )

    eps = _value(metrics, "eps_diluted")
    pe = _value(metrics, "pe_ratio")
    if pe and pe.reason == NOT_MEANINGFUL_NEGATIVE_EARNINGS:
        findings.append(
            Finding(
                id="negative_earnings",
                title="Earnings per share are negative",
                detail="P/E is not meaningful when earnings are zero or negative.",
                direction="negative",
                evidence=["pe_ratio", "eps_diluted"] if eps else ["pe_ratio"],
                confidence="high",
            )
        )

    de = _value(metrics, "debt_to_equity")
    if de and de.value is not None and de.value > th["high_debt_to_equity"]:
        findings.append(
            Finding(
                id="high_leverage",
                title=f"Debt-to-equity of {_fmt(de.value, 'x')} is above {th['high_debt_to_equity']:g}x",
                detail="Debt is more than twice shareholders' equity.",
                direction="negative",
                evidence=["debt_to_equity"],
                confidence="medium",
            )
        )
    cr = _value(metrics, "current_ratio")
    if cr and cr.value is not None and cr.value < th["low_current_ratio"]:
        findings.append(
            Finding(
                id="low_liquidity",
                title=f"Current ratio of {_fmt(cr.value, 'x')} is below {th['low_current_ratio']:g}x",
                detail="Current liabilities exceed current assets.",
                direction="negative",
                evidence=["current_ratio"],
                confidence="medium",
            )
        )
    ic = _value(metrics, "interest_coverage")
    if ic and ic.value is not None and ic.value < th["low_interest_coverage"]:
        findings.append(
            Finding(
                id="low_interest_coverage",
                title=f"Interest coverage of {_fmt(ic.value, 'x')} is below {th['low_interest_coverage']:g}x",
                detail="Operating income covers interest expense less than 1.5 times.",
                direction="negative",
                evidence=["interest_coverage"],
                confidence="medium",
            )
        )
    q = _value(metrics, "ocf_to_net_income")
    if q and q.value is not None:
        low = q.value < th["low_ocf_to_net_income"]
        findings.append(
            Finding(
                id="earnings_quality",
                title=(
                    f"Operating cash flow is {_fmt(q.value, 'x')} net income"
                    + (" (below 0.8x)" if low else "")
                ),
                detail="Compares cash generated by operations with reported profit.",
                direction="negative" if low else "positive" if q.value >= 1 else "neutral",
                evidence=["ocf_to_net_income"],
                confidence="medium",
            )
        )
    fcf = _value(metrics, "free_cash_flow")
    if fcf and fcf.value is not None and fcf.value < 0:
        findings.append(
            Finding(
                id="negative_fcf",
                title="Free cash flow was negative in the latest year",
                detail="Capital expenditure exceeded operating cash flow.",
                direction="negative",
                evidence=["free_cash_flow"],
                confidence="high",
            )
        )

    if peers is not None:
        for key in ("pe_ratio", "net_margin", "roe"):
            pos = peers.position.get(key)
            med = peers.peer_median.get(key)
            own = peers.company.get(key)
            if pos in ("above", "below", "in_line") and med is not None and own is not None:
                unit = "x" if key == "pe_ratio" else "%"
                where = {"above": "above", "below": "below", "in_line": "in line with"}[pos]
                findings.append(
                    Finding(
                        id=f"peer_{key}",
                        title=f"{metric_label(key)} of {_fmt(own, unit)} is {where} the peer median of {_fmt(med, unit)}",
                        detail=f"Median of {peers.peers_with_data.get(key, 0)} peers with data.",
                        direction="neutral",
                        evidence=[key],
                        confidence="medium",
                    )
                )
    return findings


# ------------------------------------------------------------------ template text


def template_summary(
    company: str, metrics: Sequence[MetricValue], findings: Sequence[Finding]
) -> str:
    parts: list[str] = []
    order = (
        "revenue_growth_yoy",
        "net_margin",
        "roe",
        "pe_ratio",
        "debt_to_equity",
        "free_cash_flow",
    )
    for name in order:
        m = _value(metrics, name)
        if m is None:
            continue
        if m.value is None:
            parts.append(f"{metric_label(name)}: not available ({m.reason}).")
        else:
            parts.append(f"{metric_label(name)}: {_fmt(m.value, m.unit)}.")
    headline = f"Fundamental summary for {company} from reported financial statements."
    if findings:
        parts.append("Notable points: " + "; ".join(f.title for f in findings[:4]) + ".")
    parts.append("These figures describe past results and are not predictions.")
    return " ".join([headline, *parts])
