"""Conflicting findings across agents: the Risk agent's own view (Module 6, E).

Rules compare STRUCTURED fields of the agent outputs, never free text. Each hit keeps both
findings side by side; nothing is resolved and no side is treated as correct.

- "divergent_signals": different aspects of the company point in different directions
  (e.g. price trend vs profitability). This is common and is not an error in either agent.
- "contradiction": the SAME fact differs between agents (e.g. the latest close for the same
  date). Used only for that case, and only above a tolerance, so small rounding differences
  are not labelled contradictions.

Thresholds: RiskConfig.news_negative_threshold / news_positive_threshold (aggregate sentiment,
default -0.2 / +0.2), the Technical agent's RSI zones, PRICE_TOLERANCE for the same-fact check.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk import qualitative as ql
from app.agents.risk.schemas import ConflictFinding, ConflictingFinding, RiskConfig
from app.agents.technical.schemas import TechnicalOutput

PRICE_TOLERANCE = 0.01  # 1% relative difference in the same day's close


@dataclass(frozen=True)
class Facts:
    s: ql.Signals
    negative_events: list[str]  # titles of negative-sentiment corporate events
    tech_close: float | None
    tech_close_date: str | None
    fund_price: float | None
    fund_price_date: str | None


def facts(
    f: FundamentalOutput | None, t: TechnicalOutput | None, n: NewsSentimentOutput | None
) -> Facts:
    neg_events: list[str] = []
    if n is not None and n.status != "failed":
        neg_events = [
            e.title
            for e in n.corporate_events
            if e.sentiment == "negative" and e.event_type != "other"
        ]
    tech_close = tech_date = None
    if t is not None and t.status != "failed":
        m = t.metric("close")
        if m is not None and m.status == "ok":
            tech_close, tech_date = m.value, m.inputs.get("as_of")
    fund_price = fund_date = None
    if f is not None and f.status != "failed":
        m = f.metric("market_cap")
        if m is not None and m.inputs.get("price") is not None:
            fund_price, fund_date = float(m.inputs["price"]), m.period
    return Facts(ql.signals(f, t, n), neg_events, tech_close, tech_date, fund_price, fund_date)


def _trend(x: Facts) -> ConflictFinding:
    return ConflictFinding(
        agent="technical",
        statement=f"Price trend is classified as {x.s.trend}.",
        metrics={"trend": x.s.trend},
    )


def _profit(x: Facts) -> ConflictFinding:
    return ConflictFinding(
        agent="fundamental",
        statement=f"Profitability (operating and net margin) is {x.s.profitability} versus the prior year.",
        metrics=x.s.profitability_evidence,
    )


def _news(x: Facts) -> ConflictFinding:
    score = x.s.news_score or 0.0
    tone = "positive" if score > 0 else "negative"
    return ConflictFinding(
        agent="news_sentiment",
        statement=f"Recent news sentiment is {tone} (recency-weighted score {score:.2f}).",
        metrics={"sentiment_score": x.s.news_score},
    )


def _rsi(x: Facts, zone: str) -> ConflictFinding:
    return ConflictFinding(
        agent="technical",
        statement=f"{x.s.rsi_name or 'RSI'} is {x.s.rsi or 0:.1f}, in the commonly used {zone} zone.",
        metrics={x.s.rsi_name or "rsi": x.s.rsi},
    )


def _neg(x: Facts, c: RiskConfig) -> bool:
    return x.s.news_score is not None and x.s.news_score < c.news_negative_threshold


def _pos(x: Facts, c: RiskConfig) -> bool:
    return x.s.news_score is not None and x.s.news_score > c.news_positive_threshold


Hit = tuple[ConflictFinding, ConflictFinding] | None


@dataclass(frozen=True)
class Rule:
    id: str
    topic: str
    agents: tuple[str, str]
    kind: str  # divergent_signals | contradiction
    why: str
    check: Callable[[Facts, RiskConfig], Hit]


def _price_mismatch(x: Facts, c: RiskConfig) -> Hit:
    if (
        x.tech_close is None
        or x.fund_price is None
        or x.tech_close_date is None
        or x.tech_close_date != x.fund_price_date
        or x.fund_price == 0
    ):
        return None
    if abs(x.tech_close / x.fund_price - 1) <= PRICE_TOLERANCE:
        return None
    return (
        ConflictFinding(
            agent="technical",
            statement=f"The close on {x.tech_close_date} is {x.tech_close:.2f}.",
            metrics={"close": x.tech_close, "date": x.tech_close_date},
        ),
        ConflictFinding(
            agent="fundamental",
            statement=f"The price used for valuation on {x.fund_price_date} is {x.fund_price:.2f}.",
            metrics={"price": x.fund_price, "date": x.fund_price_date},
        ),
    )


RULES: tuple[Rule, ...] = (
    Rule(
        "trend_up_vs_profit_down",
        "Upward price trend while profitability is declining",
        ("technical", "fundamental"),
        "divergent_signals",
        "The share price has been rising while margins fell; price moves and reported results "
        "describe different things, so both should be read together.",
        lambda x, c: (
            (_trend(x), _profit(x))
            if x.s.trend == "upward" and x.s.profitability == "declining"
            else None
        ),
    ),
    Rule(
        "trend_down_vs_profit_up",
        "Downward price trend while profitability is improving",
        ("technical", "fundamental"),
        "divergent_signals",
        "Margins improved while the share price fell; the market may be weighing information "
        "that the latest statements do not show.",
        lambda x, c: (
            (_trend(x), _profit(x))
            if x.s.trend == "downward" and x.s.profitability == "improving"
            else None
        ),
    ),
    Rule(
        "trend_up_vs_news_negative",
        "Upward price trend while news sentiment is negative",
        ("technical", "news_sentiment"),
        "divergent_signals",
        "Recent coverage is negative although prices rose; news may not yet be reflected in "
        "prices, or may not matter to them.",
        lambda x, c: (_trend(x), _news(x)) if x.s.trend == "upward" and _neg(x, c) else None,
    ),
    Rule(
        "trend_down_vs_news_positive",
        "Downward price trend while news sentiment is positive",
        ("technical", "news_sentiment"),
        "divergent_signals",
        "Recent coverage is positive although prices fell.",
        lambda x, c: (_trend(x), _news(x)) if x.s.trend == "downward" and _pos(x, c) else None,
    ),
    Rule(
        "profit_up_vs_news_negative",
        "Improving profitability while news sentiment is negative",
        ("fundamental", "news_sentiment"),
        "divergent_signals",
        "Reported results improved but recent news is negative; the news may concern events "
        "after the latest reporting period.",
        lambda x, c: (
            (_profit(x), _news(x)) if x.s.profitability == "improving" and _neg(x, c) else None
        ),
    ),
    Rule(
        "profit_down_vs_news_positive",
        "Declining profitability while news sentiment is positive",
        ("fundamental", "news_sentiment"),
        "divergent_signals",
        "Recent news is positive although margins declined in the latest reported year.",
        lambda x, c: (
            (_profit(x), _news(x)) if x.s.profitability == "declining" and _pos(x, c) else None
        ),
    ),
    Rule(
        "rsi_overbought_vs_negative_news",
        "Overbought RSI while there are negative news events",
        ("technical", "news_sentiment"),
        "divergent_signals",
        "Strong recent price gains coincide with negative company news.",
        lambda x, c: (
            (
                _rsi(x, "overbought"),
                ConflictFinding(
                    agent="news_sentiment",
                    statement="Negative news events: " + "; ".join(x.negative_events[:3]) + ".",
                    metrics={"negative_events": len(x.negative_events)},
                )
                if x.negative_events
                else _news(x),
            )
            if x.s.rsi is not None
            and x.s.overbought is not None
            and x.s.rsi >= x.s.overbought
            and (x.negative_events or _neg(x, c))
            else None
        ),
    ),
    Rule(
        "rsi_oversold_vs_news_positive",
        "Oversold RSI while news sentiment is positive",
        ("technical", "news_sentiment"),
        "divergent_signals",
        "Strong recent price falls coincide with positive company news.",
        lambda x, c: (
            (_rsi(x, "oversold"), _news(x))
            if x.s.rsi is not None
            and x.s.oversold is not None
            and x.s.rsi <= x.s.oversold
            and _pos(x, c)
            else None
        ),
    ),
    Rule(
        "latest_price_mismatch",
        "Different closing price for the same date",
        ("technical", "fundamental"),
        "contradiction",
        "Two agents used different prices for the same day, so one of the data sources may be "
        "wrong or adjusted differently; valuation ratios depend on this price.",
        _price_mismatch,
    ),
)


def conflicting_findings(
    f: FundamentalOutput | None,
    t: TechnicalOutput | None,
    n: NewsSentimentOutput | None,
    cfg: RiskConfig,
) -> list[ConflictingFinding]:
    x = facts(f, t, n)
    out: list[ConflictingFinding] = []
    for r in RULES:
        hit = r.check(x, cfg)
        if hit is None:
            continue
        a, b = hit
        out.append(
            ConflictingFinding(
                id=r.id,
                agents=[a.agent, b.agent],
                topic=r.topic,
                finding_a=a,
                finding_b=b,
                type=r.kind,  # type: ignore[arg-type]
                why_it_matters=r.why,
                evidence=[f"{k}={v}" for k, v in {**a.metrics, **b.metrics}.items()],
            )
        )
    return out
