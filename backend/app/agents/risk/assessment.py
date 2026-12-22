"""Uncertainty and limitations (Module 6, H) and the overall risk level (I).

Overall risk points (documented in docs/calculations.md -> "Risk metrics"):
- volatility label: relatively high 2, moderate 1, relatively low 0 (not available 0);
- downside risk level from maximum drawdown: high 2, moderate 1, low 0 (not available 0);
- identified financial risks: high 2, medium 1, low 0 each, capped at 4;
- sector risks supported by news: 1 each, capped at 2.
Total out of 10: >= overall_high_points (6) "high", >= overall_moderate_points (3)
"moderate", otherwise "low".
"""

from __future__ import annotations

from app.agents.risk.schemas import (
    ConflictingFinding,
    FinancialRisk,
    HistoricalVolatility,
    InformationIssue,
    MaximumDrawdown,
    OverallRisk,
    RiskConfig,
    ScoreComponent,
    SectorRiskAssessment,
    Uncertainty,
)

STANDARD_LIMITATIONS = [
    "Past prices do not guarantee future performance.",
    "Some financial data may be unavailable or reported late.",
    "News sentiment may not reflect how the market actually reacts.",
    "The agents may disagree; disagreements are shown, not resolved.",
    "External conditions can change unexpectedly.",
]
FIN_POINTS = {"high": 2, "medium": 1, "low": 0}
FIN_CAP = 4
SECTOR_CAP = 2


def overall_risk(
    vol: HistoricalVolatility | None,
    mdd: MaximumDrawdown | None,
    financial: list[FinancialRisk],
    sector: SectorRiskAssessment | None,
    cfg: RiskConfig,
) -> OverallRisk:
    comps: list[ScoreComponent] = []
    label = vol.label if vol else None
    comps.append(
        ScoreComponent(
            name="volatility",
            points={"relatively high": 2, "moderate": 1}.get(label or "", 0),
            max_points=2,
            detail=f"volatility {label}" if label else "volatility label not available",
        )
    )
    level = mdd.downside_risk_level if mdd else None
    comps.append(
        ScoreComponent(
            name="maximum_drawdown",
            points={"high": 2, "moderate": 1}.get(level or "", 0),
            max_points=2,
            detail=f"historical downside risk {level}" if level else "drawdown not available",
        )
    )
    identified = [r for r in financial if r.status == "identified"]
    fin = min(FIN_CAP, sum(FIN_POINTS[r.severity or "low"] for r in identified))
    comps.append(
        ScoreComponent(
            name="financial_risks",
            points=fin,
            max_points=FIN_CAP,
            detail=(
                f"{len(identified)} identified: "
                + ", ".join(f"{r.name} ({r.severity})" for r in identified)
                if identified
                else "no financial risk identified"
            ),
        )
    )
    supported = [s for s in (sector.items if sector else []) if s.status == "supported_by_news"]
    comps.append(
        ScoreComponent(
            name="sector_risks",
            points=min(SECTOR_CAP, len(supported)),
            max_points=SECTOR_CAP,
            detail=f"{len(supported)} sector risk(s) supported by news",
        )
    )
    score = sum(c.points for c in comps)
    max_score = sum(c.max_points for c in comps)
    lvl = (
        "high"
        if score >= cfg.overall_high_points
        else "moderate"
        if score >= cfg.overall_moderate_points
        else "low"
    )
    return OverallRisk(
        level=lvl,  # type: ignore[arg-type]
        score=score,
        max_score=max_score,
        score_breakdown=comps,
        rule=(
            f"volatility 0-2 + drawdown 0-2 + financial risks 0-{FIN_CAP} + sector risks "
            f"0-{SECTOR_CAP}; high >= {cfg.overall_high_points}, moderate >= "
            f"{cfg.overall_moderate_points}, otherwise low"
        ),
    )


def uncertainty(
    *,
    vol: HistoricalVolatility | None,
    mdd: MaximumDrawdown | None,
    financial: list[FinancialRisk],
    sector: SectorRiskAssessment | None,
    conflicts: list[ConflictingFinding],
    issues: list[InformationIssue],
    price_source: str | None,
    model_disagreements: int,
    extra_limitations: list[str],
) -> Uncertainty:
    src = f" (source: {price_source})" if price_source else ""
    known: list[str] = []
    if vol and vol.annualised_hv is not None:
        known.append(
            f"Annualised historical volatility {vol.annualised_hv:.2f}% over {vol.n_returns} daily "
            f"returns{src}" + (f", {vol.label}" if vol.label else "") + "."
        )
    if mdd and mdd.max_drawdown_pct is not None:
        known.append(f"Maximum drawdown {mdd.max_drawdown_pct:.2f}% ({mdd.recovery_status}){src}.")
    for r in financial:
        if r.status != "cannot_confirm":
            first = r.evidence[0] if r.evidence else None
            via = f" (source: {first.source})" if first and first.source else ""
            known.append(f"{r.name}: {r.status.replace('_', ' ')}{via}.")
    if sector:
        for s in sector.items:
            if s.status == "supported_by_news":
                known.append(f"Sector risk supported by news: {s.theme}")
    uncertain: list[str] = [f"{c.topic} ({c.type.replace('_', ' ')})." for c in conflicts]
    uncertain.extend(i.detail for i in issues if i.kind == "unverifiable")
    uncertain.extend(
        f"{r.name}: cannot be confirmed. {r.reason}"
        for r in financial
        if r.status == "cannot_confirm"
    )
    if model_disagreements:
        uncertain.append(
            f"The sentiment models disagreed on {model_disagreements} news article(s)."
        )
    if vol and vol.label_basis == "own_history":
        uncertain.append(
            "The volatility label compares the stock with its own history only (benchmark not available)."
        )
    if sector and sector.available:
        general = sum(1 for s in sector.items if s.status == "general_sector_consideration")
        if general:
            uncertain.append(
                f"{general} sector theme(s) are general considerations without company-specific news."
            )
    missing = [
        f"{i.title}: {i.detail}"
        for i in issues
        if i.kind in ("missing", "incomplete", "outdated", "unavailable")
    ]
    if sector and not sector.available and sector.reason:
        missing.append(f"Sector risks: {sector.reason}.")
    limitations = STANDARD_LIMITATIONS + [
        x for x in extra_limitations if x not in STANDARD_LIMITATIONS
    ]
    return Uncertainty(known=known, uncertain=uncertain, missing=missing, limitations=limitations)


def summary_template(
    overall: OverallRisk,
    vol: HistoricalVolatility | None,
    mdd: MaximumDrawdown | None,
    financial: list[FinancialRisk],
    sector: SectorRiskAssessment | None,
    conflicts: list[ConflictingFinding],
    disclaimer_sentence: str,
) -> str:
    parts = [
        f"Overall historical risk level: {overall.level} ({overall.score} of {overall.max_score} points)."
    ]
    if vol and vol.annualised_hv is not None:
        parts.append(
            f"Annualised volatility was {vol.annualised_hv:.2f}%"
            + (f", {vol.label} ({vol.label_reason})." if vol.label else ".")
        )
    if mdd and mdd.max_drawdown_pct is not None and mdd.peak_date and mdd.trough_date:
        parts.append(
            f"The largest fall from a peak was {mdd.max_drawdown_pct:.2f}% "
            f"({mdd.peak_date.isoformat()} to {mdd.trough_date.isoformat()}), "
            f"{mdd.recovery_status}; historical downside risk is {mdd.downside_risk_level}."
        )
    for r in financial:
        if r.status == "identified":
            parts.append(f"{r.name} ({r.severity}): {r.reason}")
    if sector:
        for s in sector.items:
            if s.status == "supported_by_news":
                parts.append(f"Sector risk with supporting news ({s.category}): {s.theme}")
    if conflicts:
        parts.append(
            f"{len(conflicts)} conflicting finding(s) between agents are listed side by side."
        )
    parts.append(disclaimer_sentence)
    return " ".join(parts)
