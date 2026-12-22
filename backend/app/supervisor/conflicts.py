"""Workflow-level conflict detection (Module 7).

Compares the STRUCTURED agent outputs, never free text. The Supervisor only records that two
findings do not point the same way; both are preserved and no winner is picked.

Types
- divergent_signals: different aspects of the company point in different directions (price trend
  vs profitability). Neither agent is wrong.
- contradiction: the SAME fact differs between two agents (e.g. the close of the same day).
- data_conflict: news sources report different values for the same event (News agent
  `conflicts`, status "conflicting_reports").

Topics compared here: trend vs profitability, trend vs news, fundamentals vs news. The Risk
agent's own `conflicting_findings` are merged in; the same agents + topic is kept once
(`reported_by` then lists both).

Severity (attention level, not a judgement of the company): contradiction = high;
data_conflict = high when the sources disagree on the outcome, else medium; divergent_signals =
medium, or low when it rests on an RSI zone.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import Conflict as NewsConflict
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.qualitative import Signals, signals
from app.agents.risk.schemas import ConflictFinding, ConflictingFinding, RiskConfig, RiskOutput
from app.agents.technical.schemas import TechnicalOutput

from .state import AgentName

ConflictType = Literal["divergent_signals", "contradiction", "data_conflict"]
Severity = Literal["low", "medium", "high"]
Way = Literal["up", "down"]

# agent_name used inside agent outputs -> Supervisor name
SHORT_NAME: dict[str, AgentName] = {
    "fundamental": "fundamental",
    "technical": "technical",
    "news_sentiment": "news",
    "news": "news",
    "risk": "risk",
}
# Risk-agent rule id -> topic, so the same comparison is not listed twice.
RISK_TOPICS = {
    "trend_up_vs_profit_down": "trend_vs_profitability",
    "trend_down_vs_profit_up": "trend_vs_profitability",
    "trend_up_vs_news_negative": "trend_vs_news",
    "trend_down_vs_news_positive": "trend_vs_news",
    "profit_up_vs_news_negative": "fundamentals_vs_news",
    "profit_down_vs_news_positive": "fundamentals_vs_news",
    "rsi_overbought_vs_negative_news": "rsi_vs_news",
    "rsi_oversold_vs_news_positive": "rsi_vs_news",
    "latest_price_mismatch": "latest_price",
}
DIRECTION_ROWS = ("total_revenue", "net_income", "operating_margin", "net_margin")
MIN_DIRECTION_ROWS = 2


class FindingSide(BaseModel):
    agent: AgentName
    statement: str
    evidence: list[str] = Field(default_factory=list)  # "metric=value" or source URLs


class ResearchConflict(BaseModel):
    id: str
    agents: list[AgentName]
    topic: str
    finding_a: FindingSide
    finding_b: FindingSide
    other_findings: list[FindingSide] = Field(default_factory=list)  # 3rd+ news source
    type: ConflictType
    needs_attention_because: str
    severity: Severity
    reported_by: list[Literal["supervisor", "risk", "news"]]


# ------------------------------------------------------------------ the two sides


def fundamental_direction(f: FundamentalOutput | None) -> tuple[Way | None, list[str]]:
    """Up/down when revenue, net income and margins that changed all changed the same way
    (at least MIN_DIRECTION_ROWS of them); otherwise None (mixed or not enough data)."""
    if f is None:
        return None, []
    dirs = {
        r.metric: r.direction
        for r in f.history
        if r.metric in DIRECTION_ROWS and r.direction in ("improving", "declining")
    }
    evidence = [f"{k}={v}" for k, v in dirs.items()]
    values = set(dirs.values())
    if len(dirs) < MIN_DIRECTION_ROWS or len(values) != 1:
        return None, evidence
    return ("up" if values == {"improving"} else "down"), evidence


def _trend_way(s: Signals) -> Way | None:
    return {"upward": "up", "downward": "down"}.get(s.trend or "")  # type: ignore[return-value]


def _profit_way(s: Signals) -> Way | None:
    return {"improving": "up", "declining": "down"}.get(s.profitability or "")  # type: ignore[return-value]


def _news_way(s: Signals, cfg: RiskConfig) -> Way | None:
    if s.news_score is None:
        return None
    if s.news_score < cfg.news_negative_threshold:
        return "down"
    return "up" if s.news_score > cfg.news_positive_threshold else None


def _trend_side(s: Signals) -> FindingSide:
    return FindingSide(
        agent="technical",
        statement=f"Price trend is classified as {s.trend}.",
        evidence=[f"trend={s.trend}"],
    )


def _news_side(s: Signals) -> FindingSide:
    tone = "positive" if (s.news_score or 0) > 0 else "negative"
    return FindingSide(
        agent="news",
        statement=f"Aggregate news sentiment is {tone} (score {s.news_score:.2f}).",
        evidence=[f"sentiment_score={s.news_score}"],
    )


def _divergent(topic: str, a: FindingSide, b: FindingSide, why: str) -> ResearchConflict:
    return ResearchConflict(
        id=topic,
        agents=[a.agent, b.agent],
        topic=topic,
        finding_a=a,
        finding_b=b,
        type="divergent_signals",
        needs_attention_because=why,
        severity="medium",
        reported_by=["supervisor"],
    )


def _own_rules(
    f: FundamentalOutput | None,
    t: TechnicalOutput | None,
    n: NewsSentimentOutput | None,
    cfg: RiskConfig,
) -> list[ResearchConflict]:
    s = signals(f, t, n)
    trend, profit, news = _trend_way(s), _profit_way(s), _news_way(s, cfg)
    fund, fund_evidence = fundamental_direction(f)
    out: list[ResearchConflict] = []
    if trend and profit and trend != profit:
        out.append(
            _divergent(
                "trend_vs_profitability",
                _trend_side(s),
                FindingSide(
                    agent="fundamental",
                    statement=f"Operating and net margins are {s.profitability} versus the "
                    "prior year.",
                    evidence=[f"{k}={v}" for k, v in s.profitability_evidence.items()],
                ),
                "The share price and reported profitability moved in opposite directions; they "
                "describe different things and should be read together.",
            )
        )
    if trend and news and trend != news:
        out.append(
            _divergent(
                "trend_vs_news",
                _trend_side(s),
                _news_side(s),
                "The price trend and recent news coverage point in opposite directions.",
            )
        )
    if fund and news and fund != news:
        word = "improving" if fund == "up" else "declining"
        out.append(
            _divergent(
                "fundamentals_vs_news",
                FindingSide(
                    agent="fundamental",
                    statement=f"Reported results are {word} versus the prior year.",
                    evidence=fund_evidence,
                ),
                _news_side(s),
                "Reported results and recent news point in opposite directions; the news may "
                "concern events after the latest reporting period.",
            )
        )
    return out


# ------------------------------------------------------------------ carried over


def _news_conflict(c: NewsConflict) -> ResearchConflict | None:
    sides = [
        FindingSide(
            agent="news",
            statement=f"{v.source} reports {c.field.replace('_', ' ')}: {v.value}",
            evidence=[v.url],
        )
        for v in c.values_by_source
    ]
    if len(sides) < 2:
        return None
    return ResearchConflict(
        id=f"news:{c.cluster_id}:{c.field}",
        agents=["news"],
        topic=f"{c.field.replace('_', ' ')} of “{c.event_title}”",
        finding_a=sides[0],
        finding_b=sides[1],
        other_findings=sides[2:],
        type="data_conflict",
        needs_attention_because="News sources report different values for the same event, so "
        "it is not verified.",
        severity="high" if c.field == "outcome" else "medium",
        reported_by=["news"],
    )


def _side(c: ConflictFinding) -> FindingSide:
    return FindingSide(
        agent=SHORT_NAME[c.agent],
        statement=c.statement,
        evidence=[f"{k}={v}" for k, v in c.metrics.items()],
    )


def _risk_conflict(c: ConflictingFinding) -> ResearchConflict:
    a, b = _side(c.finding_a), _side(c.finding_b)
    topic = RISK_TOPICS.get(c.id, c.topic)
    severity: Severity = (
        "high" if c.type == "contradiction" else "low" if topic == "rsi_vs_news" else "medium"
    )
    return ResearchConflict(
        id=topic if c.id in RISK_TOPICS else f"risk:{c.id}",
        agents=[a.agent, b.agent],
        topic=topic,
        finding_a=a,
        finding_b=b,
        type=c.type,
        needs_attention_because=c.why_it_matters,
        severity=severity,
        reported_by=["risk"],
    )


# ------------------------------------------------------------------ entry point


def detect_conflicts(
    fundamental: FundamentalOutput | None,
    technical: TechnicalOutput | None,
    news: NewsSentimentOutput | None,
    risk: RiskOutput | None,
    cfg: RiskConfig | None = None,
) -> list[ResearchConflict]:
    """Every conflict once, keyed by (agents, topic). `None` means the agent has no result."""
    found = _own_rules(fundamental, technical, news, cfg or RiskConfig())
    for nc in news.conflicts if news else []:
        carried = _news_conflict(nc)
        if carried is not None:
            found.append(carried)
    if risk is not None:
        found += [_risk_conflict(c) for c in risk.conflicting_findings]
    unique: dict[tuple[frozenset[str], str], ResearchConflict] = {}
    for c in found:
        key = (frozenset(c.agents), c.topic)
        first = unique.setdefault(key, c)
        if first is not c:
            first.reported_by += [r for r in c.reported_by if r not in first.reported_by]
    return list(unique.values())
