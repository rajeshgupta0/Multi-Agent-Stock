"""Pure functions for the News & Sentiment agent: combining sentiment, grounding summaries,
aggregation, timeline, corporate events and rule-based conflict detection.

Formulas, thresholds and the half-life are documented in docs/calculations.md →
"News sentiment".
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import date, datetime

from app.agents.news_sentiment.events import (
    article_text,
    extract_amounts,
    reliability,
    same_amount,
)
from app.agents.news_sentiment.schemas import (
    ArticleFlag,
    ArticleOut,
    Confidence,
    Conflict,
    CorporateEvent,
    EventSource,
    FinbertScores,
    NewsArticleIn,
    SentimentAggregate,
    SentimentLabel,
    SentimentMethod,
    TimelinePoint,
    ValueBySource,
)
from app.llm.guardrails import assert_no_new_numbers

HALF_LIFE_DAYS = 7.0
SENTIMENT_VALUE: dict[str, int] = {"positive": 1, "neutral": 0, "negative": -1}
FINBERT_HIGH = 0.80  # top FinBERT probability ≥ 0.80 → high confidence
FINBERT_MEDIUM = 0.60  # ≥ 0.60 → medium, else low
SUMMARY_MAX_CHARS = 300
SUMMARY_TOLERANCE = 0.001  # a summary number must match a source number (rounding only)


# ------------------------------------------------------------------ sentiment


def finbert_confidence(scores: FinbertScores) -> Confidence:
    top = max(scores.probabilities.values())
    if top >= FINBERT_HIGH:
        return "high"
    if top >= FINBERT_MEDIUM:
        return "medium"
    return "low"


def combine_sentiment(
    finbert: FinbertScores | None,
    llm_label: SentimentLabel | None,
    llm_confidence: Confidence | None,
) -> tuple[SentimentLabel | None, Confidence | None, SentimentMethod, list[ArticleFlag]]:
    """Final label = the LLM label when its confidence is high or medium; otherwise FinBERT;
    otherwise a low-confidence LLM label; otherwise unavailable. 'model_disagreement' is
    flagged whenever both ran and their labels differ."""
    flags: list[ArticleFlag] = []
    if finbert is not None and llm_label is not None and finbert.label != llm_label:
        flags.append("model_disagreement")
    if llm_label is not None and llm_confidence in ("high", "medium"):
        return llm_label, llm_confidence, "llm", flags
    if finbert is not None:
        return finbert.label, finbert_confidence(finbert), "finbert", flags
    if llm_label is not None:
        return llm_label, "low", "llm_low_confidence", flags
    return None, None, "unavailable", [*flags, "sentiment_unavailable"]


# ------------------------------------------------------------------ summaries


def source_numbers(a: NewsArticleIn) -> list[float]:
    from app.llm.guardrails import extract_numbers

    return [v for _raw, v in extract_numbers(article_text(a))]


def summary_is_grounded(summary: str, a: NewsArticleIn) -> tuple[bool, list[str]]:
    """Every number in the summary must appear in the headline/description/snippet."""
    check = assert_no_new_numbers(summary, source_numbers(a), SUMMARY_TOLERANCE)
    return check.ok, check.violations


_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def extractive_summary(a: NewsArticleIn) -> tuple[str, str]:
    """Without an LLM: the first one or two sentences of the description (≤ 300 chars), else
    the headline. Both are the source's own words, so they are grounded by construction."""
    desc = (a.description or "").strip()
    if desc and desc.lower() != a.headline.strip().lower():
        out = ""
        for sentence in _SENTENCE.split(desc)[:2]:
            candidate = f"{out} {sentence}".strip()
            if len(candidate) > SUMMARY_MAX_CHARS:
                break
            out = candidate
        if out:
            return out, "description"
    return a.headline, "headline"


# ------------------------------------------------------------------ aggregation


def article_time(a: ArticleOut) -> datetime:
    return a.published_at or a.retrieved_at


def recency_weight(age_days: float, half_life: float = HALF_LIFE_DAYS) -> float:
    """w = 0.5 ** (age_days / half_life); an item one half-life old counts half."""
    return float(0.5 ** (max(age_days, 0.0) / half_life))


def cluster_sizes(articles: Iterable[ArticleOut]) -> dict[str, int]:
    sizes: Counter[str] = Counter()
    for a in articles:
        sizes[cluster_key(a)] += 1
    return dict(sizes)


def cluster_key(a: ArticleOut) -> str:
    return str(a.cluster_id) if a.cluster_id else f"article:{a.id}"


def aggregate(
    articles: Sequence[ArticleOut], as_of: datetime, half_life: float = HALF_LIFE_DAYS
) -> SentimentAggregate:
    """score = Σ wᵢ·sᵢ / Σ wᵢ over scored articles, sᵢ ∈ {+1, 0, −1},
    wᵢ = 0.5^(ageᵢ/half_life) / (size of the article's duplicate cluster), so one story
    reported by five outlets counts once."""
    counts = {"positive": 0, "negative": 0, "neutral": 0, "unavailable": 0}
    for a in articles:
        counts[a.sentiment or "unavailable"] += 1
    scored = [a for a in articles if a.sentiment is not None]
    n = len(scored)
    shares: dict[str, float | None] = {
        k: (round(counts[k] / n, 6) if n else None) for k in ("positive", "negative", "neutral")
    }
    sizes = cluster_sizes(scored)
    num = den = 0.0
    for a in scored:
        age = (as_of - article_time(a)).total_seconds() / 86400
        w = recency_weight(age, half_life) / sizes[cluster_key(a)]
        num += w * SENTIMENT_VALUE[a.sentiment or "neutral"]
        den += w
    score = round(num / den, 6) if den > 0 else None
    if score is None:
        explanation = "Not available: no article could be scored."
    else:
        explanation = (
            "Recency-weighted average of article sentiment (+1 positive, 0 neutral, −1 negative). "
            f"Weights halve every {half_life:g} days, and near-duplicate reports of one story share "
            "a single weight. It describes the tone of recent coverage, not future performance."
        )
    return SentimentAggregate(
        article_count=len(articles),
        scored_count=n,
        counts=counts,
        shares=shares,
        recency_weighted_score=score,
        half_life_days=half_life,
        score_explanation=explanation,
    )


def timeline(articles: Sequence[ArticleOut]) -> list[TimelinePoint]:
    days: dict[date, list[str]] = defaultdict(list)
    for a in articles:
        if a.sentiment is not None:
            days[article_time(a).date()].append(a.sentiment)
    points = []
    for day in sorted(days):
        labels = days[day]
        c = Counter(labels)
        points.append(
            TimelinePoint(
                date=day,
                positive=c["positive"],
                negative=c["negative"],
                neutral=c["neutral"],
                mean_score=round(sum(SENTIMENT_VALUE[x] for x in labels) / len(labels), 6),
            )
        )
    return points


# ------------------------------------------------------------------ clusters and events


def group_clusters(articles: Sequence[ArticleOut]) -> dict[str, list[ArticleOut]]:
    groups: dict[str, list[ArticleOut]] = defaultdict(list)
    for a in articles:
        groups[cluster_key(a)].append(a)
    return dict(groups)


def distinct_sources(members: Sequence[ArticleOut]) -> int:
    return len({(m.source_name or m.url).lower() for m in members})


def rule_conflicts(
    key: str, members: Sequence[ArticleOut], inputs: dict[str, NewsArticleIn]
) -> list[Conflict]:
    """Deal values: within one currency, two sources that state amounts with no value in
    common conflict. Amounts in different currencies are never compared (no FX)."""
    by_currency: dict[str, list[tuple[ArticleOut, list[float], list[str]]]] = defaultdict(list)
    for m in members:
        src = inputs.get(str(m.id))
        if src is None:
            continue
        amounts = extract_amounts(article_text(src))
        for currency in {x.currency for x in amounts}:
            same = [x for x in amounts if x.currency == currency]
            by_currency[currency].append((m, [x.value for x in same], [x.raw for x in same]))
    conflicts: list[Conflict] = []
    for stated in by_currency.values():
        if len(stated) < 2 or distinct_sources([s[0] for s in stated]) < 2:
            continue
        first_values = stated[0][1]
        common = [
            v for v in first_values if all(any(same_amount(v, w) for w in s[1]) for s in stated)
        ]
        if common:
            continue
        conflicts.append(
            Conflict(
                cluster_id=key,
                event_title=members[0].headline,
                field="deal_value",
                values_by_source=[
                    ValueBySource(
                        source=m.source_name or m.provider, url=m.url, value=", ".join(raws)
                    )
                    for m, _values, raws in stated
                ],
                method="rule",
            )
        )
    return conflicts


def build_events(
    articles: Sequence[ArticleOut],
    conflicts: Sequence[Conflict],
    inputs: dict[str, NewsArticleIn],
) -> list[CorporateEvent]:
    conflicted = {c.cluster_id for c in conflicts}
    events: list[CorporateEvent] = []
    for key, members in group_clusters(articles).items():
        members = sorted(members, key=article_time)
        official = [m for m in members if m.source_type != "news"]
        types = Counter(t for m in members for t in m.events if t != "other")
        if not types and not official:
            continue  # media-only story with no taxonomy event: an article, not a corporate event
        event_type = types.most_common(1)[0][0] if types else "other"
        title_from = official[0] if official else members[0]
        reasons: list[str] = []
        if key in conflicted:
            reasons.append("sources disagree on reported facts")
        if not official and len(members) == 1:
            src = inputs.get(str(members[0].id))
            if src is not None and reliability(src) == "low":
                reasons.append("reported by a single low-reliability source")
        labels = Counter(m.sentiment for m in members if m.sentiment)
        dated = [m.published_at for m in members if m.published_at]
        events.append(
            CorporateEvent(
                cluster_id=key,
                event_type=event_type,
                title=title_from.headline,
                earliest_published_at=min(dated) if dated else None,
                sources=[
                    EventSource(
                        article_id=m.id,
                        source_name=m.source_name,
                        source_type=m.source_type,
                        url=m.url,
                        published_at=m.published_at,
                    )
                    for m in members
                ],
                official_confirmed=bool(official),
                confirmation=(
                    "Confirmed by official announcement" if official else "Reported by media only"
                ),
                verification="unverified" if reasons else "verified",
                unverified_reasons=reasons,
                has_conflicts=key in conflicted,
                sentiment=labels.most_common(1)[0][0] if labels else None,
            )
        )
    events.sort(
        key=lambda e: e.earliest_published_at.timestamp() if e.earliest_published_at else 0.0,
        reverse=True,
    )
    return events
