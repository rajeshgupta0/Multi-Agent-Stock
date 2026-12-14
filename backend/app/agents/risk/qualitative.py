"""Qualitative risk rules: financial flags from the Fundamental output, general sector themes,
cross-agent conflicts, missing/outdated information and the data-confidence score.

Every threshold comes from RiskConfig and is documented in docs/calculations.md →
"Risk metrics". Conflicts are listed with both sides; none is resolved.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.agents.common.schemas import AgentOutputBase
from app.agents.fundamental.schemas import FundamentalOutput, HistoryRow
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.risk_metrics import trading_days_between
from app.agents.risk.schemas import (
    ConfidenceComponent,
    CrossAgentConflict,
    DataConfidence,
    Evidence,
    RiskConfig,
    RiskFlag,
)
from app.agents.technical.schemas import TechnicalOutput

SECTOR_FILE = Path(__file__).resolve().parent / "sector_risks.yaml"
GENERAL_LABEL = "General sector consideration, not a company-specific finding."


def _row(f: FundamentalOutput, metric: str) -> HistoryRow | None:
    return next((r for r in f.history if r.metric == metric), None)


def _metric_value(o: AgentOutputBase, name: str) -> float | None:
    m = o.metric(name)
    return m.value if m is not None and m.status == "ok" else None


def _fmt(v: float, digits: int = 2) -> str:
    return f"{v:,.{digits}f}"


# ------------------------------------------------------------------ financial flags


def financial_flags(f: FundamentalOutput | None, cfg: RiskConfig) -> list[RiskFlag]:
    if f is None or f.status == "failed":
        return []
    flags: list[RiskFlag] = []
    de = _metric_value(f, "debt_to_equity")
    if de is not None and de > cfg.debt_to_equity_high:
        flags.append(
            RiskFlag(
                id="high_debt_to_equity",
                category="financial",
                severity="high" if de > 2 * cfg.debt_to_equity_high else "medium",
                title="High debt relative to equity",
                detail=f"Debt-to-equity is {_fmt(de)}, above the {_fmt(cfg.debt_to_equity_high, 1)} threshold.",
                evidence=[f"debt_to_equity={_fmt(de)}"],
            )
        )
    ic = _metric_value(f, "interest_coverage")
    if ic is not None and ic < cfg.interest_coverage_low:
        flags.append(
            RiskFlag(
                id="low_interest_coverage",
                category="financial",
                severity="high" if ic < 1 else "medium",
                title="Low interest coverage",
                detail=(
                    f"Operating income covers interest expense {_fmt(ic)} times, below the "
                    f"{_fmt(cfg.interest_coverage_low, 1)} threshold."
                ),
                evidence=[f"interest_coverage={_fmt(ic)}"],
            )
        )
    fcf = _row(f, "free_cash_flow")
    if fcf is not None:
        recent = [p for p in fcf.values[: cfg.negative_fcf_years]]
        if len(recent) == cfg.negative_fcf_years and all(
            p.value is not None and p.value < 0 for p in recent
        ):
            flags.append(
                RiskFlag(
                    id="negative_fcf",
                    category="financial",
                    severity="medium",
                    title=f"Negative free cash flow for {cfg.negative_fcf_years} or more years",
                    detail=(
                        "Free cash flow was negative in each of the latest "
                        f"{cfg.negative_fcf_years} annual periods."
                    ),
                    evidence=[f"free_cash_flow {p.period_end.isoformat()}" for p in recent],
                )
            )
    declining = [
        name
        for name in ("gross_margin", "operating_margin", "net_margin")
        if (row := _row(f, name)) is not None and row.direction == "declining"
    ]
    if declining:
        flags.append(
            RiskFlag(
                id="declining_margins",
                category="financial",
                severity="medium" if len(declining) >= 2 else "low",
                title="Declining margins",
                detail="Latest annual "
                + ", ".join(d.replace("_", " ") for d in declining)
                + " declined versus the prior year.",
                evidence=declining,
            )
        )
    ni = _row(f, "net_income")
    latest_ni = ni.values[0].value if ni is not None and ni.values else None
    if latest_ni is not None and latest_ni < 0:
        flags.append(
            RiskFlag(
                id="negative_earnings",
                category="financial",
                severity="high",
                title="Negative earnings",
                detail=f"Net income for {ni.values[0].period_end.isoformat()} was negative.",  # type: ignore[union-attr]
                evidence=["net_income"],
            )
        )
    return flags


# ------------------------------------------------------------------ sector themes


@lru_cache
def load_sector_risks(path: str = str(SECTOR_FILE)) -> list[dict[str, Any]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    entries = data.get("sectors", [])
    if not isinstance(entries, list):
        raise ValueError("sector_risks.yaml: 'sectors' must be a list")
    return [e for e in entries if isinstance(e, dict)]


def sector_themes(sector: str | None, industry: str | None) -> tuple[str | None, list[str]]:
    entries = load_sector_risks()
    for field in (industry, sector):
        if not field:
            continue
        low = field.lower()
        for e in entries:
            if any(str(m).lower() in low for m in e.get("match", [])):
                return str(e.get("name")), [str(t) for t in e.get("themes", [])]
    return None, []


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


Rule = tuple[str, str, Callable[[Signals, RiskConfig], tuple[Evidence, Evidence] | None]]


def _trend_ev(s: Signals) -> Evidence:
    return Evidence(
        agent="technical",
        statement=f"Price trend is classified as {s.trend}.",
        metrics={"trend": s.trend},
    )


def _news_ev(s: Signals) -> Evidence:
    tone = "positive" if (s.news_score or 0) > 0 else "negative"
    return Evidence(
        agent="news_sentiment",
        statement=f"Recent news sentiment is {tone} (recency-weighted score {_fmt(s.news_score or 0)}).",
        metrics={"sentiment_score": s.news_score},
    )


def _profit_ev(s: Signals) -> Evidence:
    return Evidence(
        agent="fundamental",
        statement=f"Profitability (operating and net margin) is {s.profitability} versus the prior year.",
        metrics=s.profitability_evidence,
    )


def _rsi_ev(s: Signals, zone: str) -> Evidence:
    return Evidence(
        agent="technical",
        statement=f"{s.rsi_name or 'RSI'} is {_fmt(s.rsi or 0, 1)}, in the commonly used {zone} zone.",
        metrics={s.rsi_name or "rsi": s.rsi},
    )


CONFLICT_RULES: list[Rule] = [
    (
        "trend_up_vs_profit_down",
        "Upward price trend while profitability is declining",
        lambda s, c: (
            (_trend_ev(s), _profit_ev(s))
            if s.trend == "upward" and s.profitability == "declining"
            else None
        ),
    ),
    (
        "trend_down_vs_profit_up",
        "Downward price trend while profitability is improving",
        lambda s, c: (
            (_trend_ev(s), _profit_ev(s))
            if s.trend == "downward" and s.profitability == "improving"
            else None
        ),
    ),
    (
        "news_positive_vs_trend_down",
        "Positive news sentiment while the price trend is downward",
        lambda s, c: (
            (_news_ev(s), _trend_ev(s))
            if s.news_score is not None
            and s.news_score > c.news_positive_threshold
            and s.trend == "downward"
            else None
        ),
    ),
    (
        "news_negative_vs_trend_up",
        "Negative news sentiment while the price trend is upward",
        lambda s, c: (
            (_news_ev(s), _trend_ev(s))
            if s.news_score is not None
            and s.news_score < c.news_negative_threshold
            and s.trend == "upward"
            else None
        ),
    ),
    (
        "rsi_overbought_vs_news_negative",
        "Overbought RSI while news sentiment is negative",
        lambda s, c: (
            (_rsi_ev(s, "overbought"), _news_ev(s))
            if s.rsi is not None
            and s.overbought is not None
            and s.rsi >= s.overbought
            and s.news_score is not None
            and s.news_score < c.news_negative_threshold
            else None
        ),
    ),
    (
        "rsi_oversold_vs_news_positive",
        "Oversold RSI while news sentiment is positive",
        lambda s, c: (
            (_rsi_ev(s, "oversold"), _news_ev(s))
            if s.rsi is not None
            and s.oversold is not None
            and s.rsi <= s.oversold
            and s.news_score is not None
            and s.news_score > c.news_positive_threshold
            else None
        ),
    ),
]


def cross_agent_conflicts(s: Signals, cfg: RiskConfig) -> list[CrossAgentConflict]:
    out: list[CrossAgentConflict] = []
    for rule_id, title, check in CONFLICT_RULES:
        hit = check(s, cfg)
        if hit is not None:
            out.append(
                CrossAgentConflict(rule_id=rule_id, title=title, finding_a=hit[0], finding_b=hit[1])
            )
    return out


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
