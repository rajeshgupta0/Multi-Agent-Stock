"""News & Sentiment agent: grounding guardrail, sentiment combination, aggregation maths,
conflict detection and official-vs-media labelling. LLM and FinBERT are mocked; all articles
are SYNTHETIC test data."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.agents.common.schemas import SecurityRef
from app.agents.news_sentiment import analysis as an
from app.agents.news_sentiment.agent import NewsSentimentAgent
from app.agents.news_sentiment.events import detect_events, extract_amounts
from app.agents.news_sentiment.schemas import (
    ArticleOut,
    FinbertScores,
    NewsArticleIn,
    NewsSentimentInput,
)
from app.core.markets import Exchange
from app.llm.client import LLMTransportError
from tests.llm_helpers import FakeFinbert, articles_in, fake_llm

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
SEC = SecurityRef(symbol="INFY", exchange=Exchange.NSE, currency="INR")
CLUSTER = uuid.uuid4()


def art(
    headline: str,
    *,
    description: str | None = None,
    source: str = "Example Wire",
    source_type: str = "news",
    days_ago: float = 1,
    cluster: uuid.UUID | None = None,
    relevance: float = 1.0,
    url: str | None = None,
) -> NewsArticleIn:
    return NewsArticleIn(
        id=uuid.uuid4(),
        headline=headline,
        description=description,
        url=url or f"https://news.example.test/{uuid.uuid4().hex[:8]}",
        source_name=source,
        source_type=source_type,  # type: ignore[arg-type]
        published_at=NOW - timedelta(days=days_ago),
        retrieved_at=NOW,
        relevance_score=relevance,
        cluster_id=cluster,
        provider="newsapi" if source_type == "news" else "nse_announcements",
    )


def out(label: str | None, days_ago: float, cluster: uuid.UUID | None = None) -> ArticleOut:
    return ArticleOut(
        id=uuid.uuid4(),
        headline="h",
        summary="h",
        summary_method="headline",
        url=f"https://x.example.test/{uuid.uuid4().hex[:6]}",
        source_name="S",
        source_type="news",
        provider="p",
        published_at=NOW - timedelta(days=days_ago),
        retrieved_at=NOW,
        sentiment=label,  # type: ignore[arg-type]
        confidence="high" if label else None,
        method="llm" if label else "unavailable",
        rationale=None,
        cluster_id=cluster,
    )


def make_input(articles: list[NewsArticleIn], **kw: Any) -> NewsSentimentInput:
    return NewsSentimentInput(
        security=SEC,
        company_name="Infosys Limited",
        window_days=30,
        as_of=NOW,
        articles=articles,
        **kw,
    )


# ------------------------------------------------------------------ grounding guardrail


def test_summary_numbers_must_appear_in_source() -> None:
    a = art("Infosys revenue rises 12% to Rs 40,000 crore", description="Quarterly results.")
    assert an.summary_is_grounded("Revenue rose 12% to Rs 40,000 crore.", a) == (True, [])
    ok, bad = an.summary_is_grounded("Revenue rose 15% in the quarter.", a)
    assert not ok and bad == ["15%"]
    assert an.summary_is_grounded("Revenue rose in the quarter.", a)[0]  # no numbers is fine


def test_extractive_summary_uses_source_words_only() -> None:
    a = art(
        "Infosys signs deal",
        description="Infosys signed a deal with Example Corp. It runs five years. More text.",
    )
    assert an.extractive_summary(a) == (
        "Infosys signed a deal with Example Corp. It runs five years.",
        "description",
    )
    assert an.extractive_summary(art("Only a headline")) == ("Only a headline", "headline")


async def test_llm_summary_with_invented_number_is_regenerated_then_falls_back() -> None:
    good = art(
        "Infosys wins contract from Example Bank", description="The deal is worth $250 million."
    )
    stubborn = art("Infosys opens new office in Pune", description="The office opened on Monday.")

    def responder(_system: str, user: str) -> dict[str, Any]:
        if "Articles:" not in user:
            return {"summary_text": "Coverage was positive."}
        retry = "previous summaries" in user
        items = []
        for a in articles_in(user):
            if a["headline"].startswith("Infosys wins"):
                summary = (
                    "Infosys won a contract worth $250 million from Example Bank."
                    if retry
                    else "Infosys won a contract worth $300 million."
                )
            else:
                summary = "The office will employ 5,000 people."  # never grounded
            items.append(
                {
                    "index": a["index"],
                    "label": "positive",
                    "confidence": "high",
                    "rationale": "The article reports a new contract.",
                    "event_types": ["partnership_contract"],
                    "summary": summary,
                }
            )
        return {"items": items}

    llm, transport = fake_llm(responder)
    o = await NewsSentimentAgent(llm, FakeFinbert()).run(make_input([good, stubborn]))
    by = {a.headline: a for a in o.articles}
    assert (
        by[good.headline].summary == "Infosys won a contract worth $250 million from Example Bank."
    )
    assert by[good.headline].summary_method == "llm"
    assert by[stubborn.headline].summary == stubborn.headline
    assert "summary_fallback" in by[stubborn.headline].flags
    assert any("previous summaries" in c for c in transport.calls)


async def test_llm_entities_must_be_quoted_from_text() -> None:
    a = art(
        "Infosys to acquire Example Labs",
        description="Infosys agreed to buy Example Labs for $120 million.",
    )

    def responder(_s: str, user: str) -> dict[str, Any]:
        if "Articles:" not in user:
            return {"summary_text": "Coverage was positive."}
        return {
            "items": [
                {
                    "index": 0,
                    "label": "positive",
                    "confidence": "medium",
                    "rationale": "A purchase is reported.",
                    "event_types": ["acquisition_merger", "not_a_type"],
                    "counterparty": "Example Labs",
                    "deal_value": "$150 million",
                    "dates": ["next week"],
                    "summary": "Infosys agreed to buy Example Labs.",
                }
            ]
        }

    llm, _t = fake_llm(responder)
    o = await NewsSentimentAgent(llm, None).run(make_input([a]))
    x = o.articles[0]
    assert x.entities.counterparty == "Example Labs"
    assert x.entities.deal_value is None and x.entities.dates == []  # not in the text
    assert x.events == ["acquisition_merger"]


# ------------------------------------------------------------------ sentiment combination


def fb(label: str, top: float) -> FinbertScores:
    rest = (1 - top) / 2
    probs = {k: (top if k == label else rest) for k in ("positive", "negative", "neutral")}
    return FinbertScores(label=label, probabilities=probs)  # type: ignore[arg-type]


def test_combination_rules() -> None:
    assert an.combine_sentiment(fb("positive", 0.9), "negative", "medium") == (
        "negative",
        "medium",
        "llm",
        ["model_disagreement"],
    )
    assert an.combine_sentiment(fb("positive", 0.9), "negative", "low") == (
        "positive",
        "high",
        "finbert",
        ["model_disagreement"],
    )
    assert an.combine_sentiment(fb("neutral", 0.55), None, None) == (
        "neutral",
        "low",
        "finbert",
        [],
    )
    assert an.combine_sentiment(None, "negative", "low") == (
        "negative",
        "low",
        "llm_low_confidence",
        [],
    )
    assert an.combine_sentiment(None, None, None) == (
        None,
        None,
        "unavailable",
        ["sentiment_unavailable"],
    )


async def test_finbert_only_when_no_llm_and_says_so() -> None:
    o = await NewsSentimentAgent(None, FakeFinbert()).run(
        make_input([art("Infosys profit jumps to a record")])
    )
    a = o.articles[0]
    assert (a.sentiment, a.method) == ("positive", "finbert")
    assert "llm_unavailable" in a.flags
    assert any(g.field == "llm" for g in o.data_gaps) and o.methods["llm"] == "not configured"
    assert not o.llm_used


async def test_nothing_available_marks_sentiment_unavailable() -> None:
    o = await NewsSentimentAgent(None, None).run(make_input([art("Infosys holds annual meeting")]))
    assert o.articles[0].sentiment is None and "sentiment_unavailable" in o.articles[0].flags
    assert o.status == "partial" and o.aggregate and o.aggregate.recency_weighted_score is None


async def test_finbert_failure_is_a_gap_not_a_crash() -> None:
    o = await NewsSentimentAgent(None, FakeFinbert(fail=True)).run(
        make_input([art("Infosys news")])
    )
    assert o.status == "partial" and any("FinBERT failed" in g.reason for g in o.data_gaps)


async def test_llm_outage_falls_back_to_finbert() -> None:
    llm, _t = fake_llm(lambda _s, _u: LLMTransportError("down"))
    o = await NewsSentimentAgent(llm, FakeFinbert()).run(make_input([art("Infosys faces probe")]))
    assert o.articles[0].method == "finbert" and o.articles[0].sentiment == "negative"
    assert any("LLM classification unavailable" in w for w in o.warnings)


# ------------------------------------------------------------------ aggregation maths


def test_recency_weighted_score_hand_computed() -> None:
    # ages 0, 7, 14 days -> weights 1, 0.5, 0.25; values +1, -1, 0
    arts = [out("positive", 0), out("negative", 7), out("neutral", 14)]
    agg = an.aggregate(arts, NOW)
    assert agg.recency_weighted_score == pytest.approx((1 - 0.5 + 0) / 1.75, abs=1e-6)
    assert agg.counts == {"positive": 1, "negative": 1, "neutral": 1, "unavailable": 0}
    assert agg.shares["positive"] == pytest.approx(1 / 3, abs=1e-6)
    assert agg.half_life_days == 7


def test_duplicate_cluster_counts_once_in_score() -> None:
    c = uuid.uuid4()
    # two copies of one positive story (weight 1 split in half) + one negative story, same age
    arts = [out("positive", 0, c), out("positive", 0, c), out("negative", 0)]
    agg = an.aggregate(arts, NOW)
    assert agg.recency_weighted_score == pytest.approx(0.0, abs=1e-9)
    assert agg.counts["positive"] == 2  # counts still count articles


def test_unscored_articles_are_excluded_and_timeline_groups_by_day() -> None:
    arts = [out("positive", 0.1), out(None, 0.2), out("negative", 1.1), out("negative", 1.2)]
    agg = an.aggregate(arts, NOW)
    assert agg.scored_count == 3 and agg.counts["unavailable"] == 1
    tl = an.timeline(arts)
    assert [(p.positive, p.negative, p.mean_score) for p in tl] == [(0, 2, -1.0), (1, 0, 1.0)]


def test_recency_weight() -> None:
    assert an.recency_weight(0) == 1.0
    assert an.recency_weight(7) == pytest.approx(0.5)
    assert an.recency_weight(-3) == 1.0  # future-dated items are not over-weighted


# ------------------------------------------------------------------ conflicts and events


def test_amount_extraction() -> None:
    got = [
        (a.currency, a.value) for a in extract_amounts("deal worth $1.2 billion, or Rs 9,950 crore")
    ]
    assert got == [("USD", 1.2e9), ("INR", 9.95e10)]


def deal_pair() -> list[NewsArticleIn]:
    return [
        art(
            "Infosys to buy Example Analytics for $1.2 billion",
            source="Wire A",
            cluster=CLUSTER,
            days_ago=1,
        ),
        art(
            "Infosys agrees to buy Example Analytics",
            description="The deal values Example Analytics at $1.5 billion.",
            source="Paper B",
            cluster=CLUSTER,
            days_ago=0.5,
        ),
    ]


async def test_rule_conflict_on_different_deal_values() -> None:
    o = await NewsSentimentAgent(None, FakeFinbert()).run(make_input(deal_pair()))
    assert len(o.conflicts) == 1
    c = o.conflicts[0]
    assert c.field == "deal_value" and c.method == "rule"
    assert {(v.source, v.value) for v in c.values_by_source} == {
        ("Wire A", "$1.2 billion"),
        ("Paper B", "$1.5 billion"),
    }
    event = o.corporate_events[0]
    assert event.has_conflicts and event.verification == "unverified"
    assert "sources disagree on reported facts" in event.unverified_reasons
    assert event.event_type == "acquisition_merger"
    assert event.confirmation == "Reported by media only"


async def test_same_values_are_not_a_conflict() -> None:
    a, b = deal_pair()
    b = b.model_copy(update={"description": "The deal values Example Analytics at $1.2 billion."})
    o = await NewsSentimentAgent(None, None).run(make_input([a, b]))
    assert o.conflicts == []


async def test_llm_conflict_values_must_be_quoted() -> None:
    def responder(_s: str, user: str) -> dict[str, Any]:
        if "Articles:" in user:
            return {
                "items": [
                    {
                        "index": i["index"],
                        "label": "positive",
                        "confidence": "high",
                        "rationale": "A purchase is reported.",
                        "event_types": ["acquisition_merger"],
                        "summary": i["headline"],
                    }
                    for i in articles_in(user)
                ]
            }
        if "report the same story" in user:
            return {
                "conflicts": [
                    {
                        "field": "deal_value",
                        "values": [
                            {"source_index": 0, "value": "$1.2 billion"},
                            {"source_index": 1, "value": "$1.5 billion"},
                        ],
                    },
                    {
                        "field": "date",
                        "values": [
                            {"source_index": 0, "value": "March 3"},
                            {"source_index": 1, "value": "April 9"},
                        ],
                    },  # not in text
                ]
            }
        return {"summary_text": "Coverage was positive."}

    llm, _t = fake_llm(responder)
    o = await NewsSentimentAgent(llm, FakeFinbert()).run(make_input(deal_pair()))
    assert [(c.field, c.method) for c in o.conflicts] == [
        ("deal_value", "rule")
    ]  # rule found it first; date dropped


async def test_official_vs_media_labelling() -> None:
    c2 = uuid.uuid4()
    arts = [
        art(
            "Infosys announces dividend",
            source="NSE",
            source_type="official_announcement",
            cluster=c2,
            days_ago=2,
        ),
        art("Infosys declares dividend, media reports", source="Wire A", cluster=c2, days_ago=1.5),
        art(
            "Infosys said to plan acquisition of a startup",
            source="Blog",
            relevance=0.5,
            days_ago=1,
        ),
        art("Infosys hosts a cricket match", source="Blog", relevance=0.5, days_ago=1),
    ]
    o = await NewsSentimentAgent(None, None).run(make_input(arts))
    events = {e.title: e for e in o.corporate_events}
    official = events["Infosys announces dividend"]
    assert (
        official.confirmation == "Confirmed by official announcement"
        and official.official_confirmed
    )
    assert official.event_type == "dividend_buyback" and len(official.sources) == 2
    assert official.earliest_published_at == NOW - timedelta(days=2)
    assert "Infosys hosts a cricket match" not in events  # media-only, no event: article only
    assert len(o.articles) == 4
    single = events["Infosys said to plan acquisition of a startup"]
    assert single.confirmation == "Reported by media only"
    assert single.verification == "unverified"
    assert single.unverified_reasons == ["reported by a single low-reliability source"]


def test_keyword_events() -> None:
    assert detect_events(art("Infosys Q2 results: net profit rises")) == ["earnings_results"]
    assert detect_events(art("Infosys names new CFO")) == ["management_change"]
    assert detect_events(art("Infosys hosts a cricket match")) == ["other"]


# ------------------------------------------------------------------ whole agent


async def test_no_articles_reports_reason_and_gaps() -> None:
    o = await NewsSentimentAgent(None, None).run(
        make_input(
            [],
            news_available=False,
            news_reason="no news source is configured for this company",
            source_gaps=["newsapi: NEWSAPI_KEY not set"],
        )
    )
    assert o.status == "partial" and not o.news_available
    assert "no news source is configured" in o.summary_text
    assert {g.field for g in o.data_gaps} >= {"news_source", "articles", "finbert", "llm"}


async def test_cached_analysis_is_reused_without_rescoring() -> None:
    first = await NewsSentimentAgent(None, FakeFinbert()).run(
        make_input([art("Infosys profit jumps")])
    )
    a = first.articles[0]
    cached_art = art("Infosys profit jumps").model_copy(update={"id": a.id})
    from app.agents.news_sentiment.schemas import ArticleAnalysis

    cached_art.cached = ArticleAnalysis(
        sentiment=a.sentiment,
        confidence=a.confidence,
        method=a.method,
        rationale=a.rationale,
        finbert=a.finbert,
        events=a.events,
        summary=a.summary,
        summary_method=a.summary_method,
        flags=a.flags,
    )
    scorer = FakeFinbert()
    second = await NewsSentimentAgent(None, scorer).run(make_input([cached_art]))
    assert scorer.seen == [] and second.articles[0].from_cache
    assert second.articles[0].sentiment == "positive"


async def test_output_numbers_come_from_python() -> None:
    o = await NewsSentimentAgent(None, FakeFinbert()).run(
        make_input(
            [art("Infosys profit jumps", days_ago=0), art("Infosys faces probe", days_ago=7)]
        )
    )
    m = {x.name: x.value for x in o.metrics}
    assert m["positive_count"] == 1 and m["negative_count"] == 1
    assert m["sentiment_score"] == pytest.approx((1 - 0.5) / 1.5, abs=1e-6)
    assert "Not investment advice" in o.disclaimer
