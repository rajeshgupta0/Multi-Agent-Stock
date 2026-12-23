"""Missing or outdated information (Module 6, F).

Every check is deterministic and documented in docs/calculations.md -> "Risk metrics":
- upstream agent unavailable (its UpstreamOutputs field is None) or failed;
- data gaps reported by the upstream agents;
- incomplete price history: fewer bars than 90% of the trading days the period needs, gaps of
  more than `price_gap_trading_days` weekdays between consecutive bars, quality score below
  `min_price_quality`;
- outdated statements: latest fiscal period end older than `statement_max_age_months`;
- stale prices: last bar older than `stale_price_trading_days` weekdays;
- old news: no article published in the last `news_recent_days`; articles older than that;
- news items missing a source URL or a publication date;
- unverifiable information: unverified events, events with conflicting reports.
"""

from __future__ import annotations

import itertools
from datetime import date, timedelta

from app.agents.common.schemas import AgentOutputBase
from app.agents.fundamental.schemas import CompanyFundamentals, FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk import qualitative as ql
from app.agents.risk.risk_metrics import trading_days_between
from app.agents.risk.schemas import InformationIssue, RiskConfig
from app.agents.technical.schemas import TechnicalOutput

# Trading days an analysis period needs (252 per year).
PERIOD_TRADING_DAYS = {"1M": 21, "3M": 63, "6M": 126, "1Y": 252, "3Y": 756, "5Y": 1260}
PERIOD_COVERAGE = 0.9  # holidays and listing gaps: 90% of the expected bars is enough
MAX_GAP_ITEMS = 15

UNAVAILABLE_TEXT = {
    "fundamental": "Fundamental analysis unavailable; financial risks could not be assessed.",
    "technical": "Technical analysis unavailable; trend and RSI comparisons were not possible.",
    "news_sentiment": (
        "News analysis unavailable; sector risks are shown as general considerations only and "
        "news-based comparisons were not possible."
    ),
}
# Used instead when the Module 2 statements still allow the financial-risk checks.
FROM_STATEMENTS_TEXT = (
    "Fundamental analysis unavailable; financial risks were assessed from the stored financial "
    "statements only."
)


def latest_fiscal_period_end(
    statements: CompanyFundamentals | None, fundamental: FundamentalOutput | None
) -> date | None:
    ends: list[date] = []
    if statements is not None:
        for s in (statements.income_annual, statements.balance_annual, statements.cashflow_annual):
            if s.available and s.periods:
                ends.append(s.periods[0].fiscal_period_end)
    if not ends:
        d = ql.latest_statement_date(fundamental)
        return d
    return max(ends)


def _issue(id_: str, kind: str, title: str, detail: str, evidence: list[str] | None = None):  # type: ignore[no-untyped-def]
    return InformationIssue(id=id_, kind=kind, title=title, detail=detail, evidence=evidence or [])  # type: ignore[arg-type]


def check_information(
    *,
    bar_dates: list[date],
    price_quality: int | None,
    analysis_period: str,
    as_of: date,
    statements: CompanyFundamentals | None,
    fundamental: FundamentalOutput | None,
    technical: TechnicalOutput | None,
    news: NewsSentimentOutput | None,
    agent_errors: dict[str, str],
    cfg: RiskConfig,
) -> list[InformationIssue]:
    out: list[InformationIssue] = []

    # ---- upstream agents
    upstream: dict[str, AgentOutputBase | None] = {
        "fundamental": fundamental,
        "technical": technical,
        "news_sentiment": news,
    }
    for name, o in upstream.items():
        if o is None or o.status == "failed":
            text = UNAVAILABLE_TEXT[name]
            if (
                name == "fundamental"
                and statements is not None
                and any(
                    s.available
                    for s in (
                        statements.income_annual,
                        statements.balance_annual,
                        statements.cashflow_annual,
                    )
                )
            ):
                text = FROM_STATEMENTS_TEXT
            why = agent_errors.get(name) or (o.error if o is not None else None)
            out.append(
                _issue(
                    f"unavailable_{name}",
                    "unavailable",
                    f"{name.replace('_', ' ').title()} analysis unavailable",
                    text + (f" Reason: {why}." if why else ""),
                )
            )
    gaps = [
        (name, g)
        for name, o in upstream.items()
        if o is not None and o.status != "failed"
        for g in o.data_gaps
    ]
    for name, g in gaps[:MAX_GAP_ITEMS]:
        out.append(
            _issue(
                f"gap_{name}_{g.field}",
                "missing",
                f"{name.replace('_', ' ').title()}: {g.field.replace('_', ' ')} not available",
                f"{g.reason}. {g.impact}".strip(),
            )
        )
    if len(gaps) > MAX_GAP_ITEMS:
        out.append(
            _issue(
                "gap_more",
                "missing",
                "More data gaps",
                f"{len(gaps) - MAX_GAP_ITEMS} further data gaps are listed in the agents' outputs.",
            )
        )

    # ---- price history
    needed = PERIOD_TRADING_DAYS.get(analysis_period)
    n = len(bar_dates)
    if n == 0:
        out.append(
            _issue(
                "no_prices",
                "missing",
                "No price history",
                "No validated closing prices were available.",
            )
        )
    else:
        if needed is not None and n < PERIOD_COVERAGE * needed:
            out.append(
                _issue(
                    "incomplete_history",
                    "incomplete",
                    "Incomplete price history",
                    f"{n} daily bars for a {analysis_period} period that needs about {needed} "
                    f"trading days; results cover a shorter history.",
                    [f"bars={n}", f"expected={needed}"],
                )
            )
        big_gaps = [
            (a, b, trading_days_between(a, b) - 1)
            for a, b in itertools.pairwise(bar_dates)
            if trading_days_between(a, b) - 1 > cfg.price_gap_trading_days
        ]
        if big_gaps:
            out.append(
                _issue(
                    "price_gaps",
                    "incomplete",
                    "Gaps in the price history",
                    f"{len(big_gaps)} gap(s) of more than {cfg.price_gap_trading_days} trading "
                    "days between consecutive bars.",
                    [
                        f"{a.isoformat()} -> {b.isoformat()} ({d} weekdays missing)"
                        for a, b, d in big_gaps[:5]
                    ],
                )
            )
        if price_quality is not None and price_quality < cfg.min_price_quality:
            out.append(
                _issue(
                    "low_price_quality",
                    "incomplete",
                    "Low price-data quality score",
                    f"Validation quality score {price_quality}/100 is below {cfg.min_price_quality}.",
                    [f"quality_score={price_quality}"],
                )
            )
        age = trading_days_between(bar_dates[-1], as_of)
        if age > cfg.stale_price_trading_days:
            out.append(
                _issue(
                    "stale_prices",
                    "outdated",
                    "Price data may be outdated",
                    f"The last bar is from {bar_dates[-1].isoformat()}, {age} trading days before "
                    f"{as_of.isoformat()} (threshold {cfg.stale_price_trading_days}).",
                    [f"last_bar={bar_dates[-1].isoformat()}"],
                )
            )

    # ---- statements
    latest = latest_fiscal_period_end(statements, fundamental)
    if latest is not None and ql.months_between(latest, as_of) > cfg.statement_max_age_months:
        out.append(
            _issue(
                "outdated_statements",
                "outdated",
                "Financial statements are older",
                f"Financial assessment is based on older information (FY ending "
                f"{latest.isoformat()}), more than {cfg.statement_max_age_months} months before "
                f"{as_of.isoformat()}.",
                [f"latest_period_end={latest.isoformat()}"],
            )
        )

    # ---- news
    if news is not None and news.status != "failed":
        cutoff = as_of - timedelta(days=cfg.news_recent_days)
        dated = [a for a in news.articles if a.published_at is not None]
        recent = [a for a in dated if a.published_at and a.published_at.date() >= cutoff]
        old = [a for a in dated if a.published_at and a.published_at.date() < cutoff]
        if not recent:
            out.append(
                _issue(
                    "no_recent_news",
                    "outdated",
                    "No recent news",
                    f"No article published in the last {cfg.news_recent_days} days was found"
                    + (f" ({news.news_reason})." if news.news_reason else "."),
                )
            )
        if old:
            out.append(
                _issue(
                    "old_news",
                    "outdated",
                    "Older news articles",
                    f"{len(old)} article(s) are older than {cfg.news_recent_days} days.",
                    [
                        f"{a.headline} ({a.published_at.date().isoformat()})"
                        for a in old[:5]
                        if a.published_at
                    ],
                )
            )
        no_url = [a for a in news.articles if not a.url]
        no_date = [a for a in news.articles if a.published_at is None]
        if no_url:
            out.append(
                _issue(
                    "news_missing_url",
                    "missing",
                    "News items without a source URL",
                    f"{len(no_url)} article(s) have no source URL and cannot be checked.",
                    [a.headline for a in no_url[:5]],
                )
            )
        if no_date:
            out.append(
                _issue(
                    "news_missing_date",
                    "missing",
                    "News items without a publication date",
                    f"{len(no_date)} article(s) have no publication date.",
                    [a.headline for a in no_date[:5]],
                )
            )
        for e in news.corporate_events:
            if e.verification == "unverified":
                out.append(
                    _issue(
                        f"unverified_{e.cluster_id}",
                        "unverifiable",
                        f"Could not be verified: {e.event_type.replace('_', ' ')}",
                        f"'{e.title}': "
                        + ("; ".join(e.unverified_reasons) or "not confirmed")
                        + ".",
                        [s.url for s in e.sources],
                    )
                )
            if e.has_conflicts:
                out.append(
                    _issue(
                        f"conflicting_{e.cluster_id}",
                        "unverifiable",
                        "Conflicting reports",
                        f"Sources disagree about '{e.title}'.",
                        [s.url for s in e.sources],
                    )
                )
    return out
