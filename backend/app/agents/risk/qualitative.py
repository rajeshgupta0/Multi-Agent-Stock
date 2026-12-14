"""Shared qualitative helpers: structured signals from the other agents (used by the conflict
rules in conflicts.py and the scenario drivers), legacy information flags, the flat sector-theme
list and the data-confidence score. Financial risks: financial_risks.py; sector risks:
sector_risks.py; conflicts: conflicts.py; missing information: data_checks.py.

Every threshold comes from RiskConfig and is documented in docs/calculations.md →
"Risk metrics". Conflicts are listed with both sides; none is resolved.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.agents.common.schemas import AgentOutputBase
from app.agents.fundamental.schemas import FundamentalOutput, HistoryRow
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.risk_metrics import trading_days_between
from app.agents.risk.schemas import (
    ConfidenceComponent,
    DataConfidence,
    RiskConfig,
    RiskFlag,
)
from app.agents.technical.schemas import TechnicalOutput

GENERAL_LABEL = "General sector consideration, not a company-specific finding."


def _row(f: FundamentalOutput, metric: str) -> HistoryRow | None:
    return next((r for r in f.history if r.metric == metric), None)


def _metric_value(o: AgentOutputBase, name: str) -> float | None:
    m = o.metric(name)
    return m.value if m is not None and m.status == "ok" else None


def _fmt(v: float, digits: int = 2) -> str:
    return f"{v:,.{digits}f}"


def sector_themes(sector: str | None, industry: str | None) -> tuple[str | None, list[str]]:
    """Flat list of the matched sector's themes (all five categories), for the legacy
    `sector_considerations` field. The structured view is app.agents.risk.sector_risks."""
    from app.agents.risk.sector_risks import CATEGORIES, match_sector

    entry = match_sector(sector, industry)
    if entry is None:
        return None, []
    return str(entry["name"]), [str(t["theme"]) for c in CATEGORIES for t in entry["risks"][c]]


# ------------------------------------------------------------------ cross-agent conflicts


@dataclass(frozen=True)
class Signals:
    trend: str | None
    rsi: float | None
    rsi_name: str | None
    overbought: float | None
    oversold: float | None
    news_score: float | None
    profitability: str | None  # "declining" | "improving" | None
    profitability_evidence: dict[str, float | str | None]


def signals(
    f: FundamentalOutput | None, t: TechnicalOutput | None, n: NewsSentimentOutput | None
) -> Signals:
    trend = t.trend if t is not None and t.status != "failed" else None
    rsi = rsi_name = overbought = oversold = None
    if t is not None and t.status != "failed":
        m = next((x for x in t.metrics if x.name.startswith("rsi_") and x.status == "ok"), None)
        if m is not None:
            rsi, rsi_name = m.value, m.name
        if t.config is not None:
            overbought, oversold = t.config.overbought, t.config.oversold
    news_score = None
    if n is not None and n.status != "failed" and n.aggregate is not None:
        news_score = n.aggregate.recency_weighted_score
    profitability = None
    evidence: dict[str, float | str | None] = {}
    if f is not None and f.status != "failed":
        dirs = {
            name: row.direction
            for name in ("operating_margin", "net_margin")
            if (row := _row(f, name)) is not None
        }
        evidence = {k: v for k, v in dirs.items()}
        if dirs and all(d == "declining" for d in dirs.values()):
            profitability = "declining"
        elif dirs and all(d == "improving" for d in dirs.values()):
            profitability = "improving"
    return Signals(trend, rsi, rsi_name, overbought, oversold, news_score, profitability, evidence)


# ------------------------------------------------------------------ missing / outdated


def latest_statement_date(f: FundamentalOutput | None) -> date | None:
    if f is None:
        return None
    ends = [r.values[0].period_end for r in f.history if r.values]
    return max(ends) if ends else None


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)


def information_flags(
    *,
    last_bar: date | None,
    as_of: date,
    fundamental: FundamentalOutput | None,
    news: NewsSentimentOutput | None,
    statuses: dict[str, str],
    errors: dict[str, str],
    cfg: RiskConfig,
) -> list[RiskFlag]:
    flags: list[RiskFlag] = []
    if last_bar is None:
        flags.append(
            RiskFlag(
                id="no_prices",
                category="information",
                severity="high",
                title="No price history",
                detail="No validated closing prices were available.",
            )
        )
    else:
        age = trading_days_between(last_bar, as_of)
        if age > cfg.stale_price_trading_days:
            flags.append(
                RiskFlag(
                    id="stale_prices",
                    category="information",
                    severity="medium",
                    title="Price data may be outdated",
                    detail=(
                        f"The last bar is from {last_bar.isoformat()}, {age} trading days before "
                        f"{as_of.isoformat()} (threshold {cfg.stale_price_trading_days})."
                    ),
                    evidence=[f"last_bar={last_bar.isoformat()}"],
                )
            )
    stmt = latest_statement_date(fundamental)
    if stmt is not None and months_between(stmt, as_of) > cfg.statement_max_age_months:
        flags.append(
            RiskFlag(
                id="stale_statements",
                category="information",
                severity="medium",
                title="Financial statements may be outdated",
                detail=(
                    f"The latest statement period ends {stmt.isoformat()}, more than "
                    f"{cfg.statement_max_age_months} months before {as_of.isoformat()}."
                ),
                evidence=[f"latest_period_end={stmt.isoformat()}"],
            )
        )
    if news is not None and news.status != "failed" and not news.news_available:
        flags.append(
            RiskFlag(
                id="no_news",
                category="information",
                severity="low",
                title="No recent news found",
                detail=news.news_reason or "No relevant news was found in the window.",
            )
        )
    for agent, status in statuses.items():
        if status in ("failed", "missing"):
            reason = errors.get(agent) or (
                "agent failed" if status == "failed" else "agent output not available"
            )
            flags.append(
                RiskFlag(
                    id=f"agent_{agent}_{status}",
                    category="information",
                    severity="medium",
                    title=f"{agent.replace('_', ' ').title()} analysis {status}",
                    detail=f"Findings from this agent are not included: {reason}.",
                )
            )
    return flags


# ------------------------------------------------------------------ data confidence


def data_confidence(
    *,
    price_quality: int | None,
    n_bars: int,
    statuses: dict[str, str],
    stale_prices: bool,
    stale_statements: bool,
    benchmark_ok: bool,
) -> DataConfidence:
    """Points out of 100: price quality 30, history length 15, agent statuses 30 (10 each),
    freshness 15 (prices 10, statements 5), benchmark 10. ≥ 75 high, ≥ 50 medium, else low."""
    comps: list[ConfidenceComponent] = []
    if price_quality is None:
        comps.append(
            ConfidenceComponent(
                name="price_quality",
                points=15,
                max_points=30,
                detail="validation score not available",
            )
        )
    else:
        comps.append(
            ConfidenceComponent(
                name="price_quality",
                points=round(30 * price_quality / 100, 2),
                max_points=30,
                detail=f"validation quality score {price_quality}/100",
            )
        )
    hist = 15 if n_bars >= 252 else 7 if n_bars >= 60 else 0
    comps.append(
        ConfidenceComponent(
            name="history_length", points=hist, max_points=15, detail=f"{n_bars} valid daily bars"
        )
    )
    for agent in ("fundamental", "technical", "news_sentiment"):
        status = statuses.get(agent, "missing")
        pts = {"completed": 10, "partial": 5}.get(status, 0)
        comps.append(
            ConfidenceComponent(name=f"agent_{agent}", points=pts, max_points=10, detail=status)
        )
    comps.append(
        ConfidenceComponent(
            name="price_freshness",
            points=0 if stale_prices else 10,
            max_points=10,
            detail="stale" if stale_prices else "recent",
        )
    )
    comps.append(
        ConfidenceComponent(
            name="statement_freshness",
            points=0 if stale_statements else 5,
            max_points=5,
            detail="stale or missing" if stale_statements else "recent",
        )
    )
    comps.append(
        ConfidenceComponent(
            name="benchmark",
            points=10 if benchmark_ok else 0,
            max_points=10,
            detail="beta available" if benchmark_ok else "beta unavailable",
        )
    )
    score = round(sum(c.points for c in comps), 2)
    level = "high" if score >= 75 else "medium" if score >= 50 else "low"
    return DataConfidence(level=level, score=score, components=comps)  # type: ignore[arg-type]
