"""LLM steps of the News & Sentiment agent, each validated in Python before use.

1. `judge_articles`: per article, the impact on THIS company (label, confidence, one-sentence
   rationale), event types, key entities and a 1-3 sentence summary. Articles go in batches of
   `BATCH_SIZE` per request. Entities must be quoted from the article text; summaries must pass
   the number-grounding guardrail (regenerated once, then the headline is used).
2. `compare_cluster`: for one story reported by several sources, which facts disagree. Every
   value must be quoted from that source's own text, or the conflict is discarded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import structlog
from pydantic import BaseModel, Field

from app.agents.news_sentiment.analysis import summary_is_grounded
from app.agents.news_sentiment.events import article_text
from app.agents.news_sentiment.schemas import (
    EVENT_TYPES,
    Confidence,
    Conflict,
    EventEntities,
    NewsArticleIn,
    SentimentLabel,
    ValueBySource,
)
from app.llm.client import LLMClient, LLMError
from app.llm.prompts import load_prompt
from app.llm.untrusted import wrap_untrusted

logger = structlog.get_logger(__name__)

BATCH_SIZE = 10
MAX_TEXT_CHARS = 1200  # per article in a prompt: headline + description + snippet


# ------------------------------------------------------------------ response models


class ArticleJudgement(BaseModel):
    index: int
    label: SentimentLabel = Field(
        description="Likely impact of this news on THIS company, not word polarity."
    )
    confidence: Confidence
    rationale: str = Field(description="One sentence citing what the article says.")
    event_types: list[str] = Field(default_factory=list)
    counterparty: str | None = Field(
        default=None, description="Other company/party, copied exactly from the text, or null."
    )
    deal_value: str | None = Field(
        default=None, description="Deal value copied exactly from the text, or null."
    )
    dates: list[str] = Field(default_factory=list, description="Dates copied from the text.")
    summary: str = Field(description="1-3 sentences, using only facts in the article text.")


class ArticleJudgements(BaseModel):
    items: list[ArticleJudgement]


class ConflictValue(BaseModel):
    source_index: int
    value: str = Field(description="Copied exactly from that source's text.")


class ClusterConflict(BaseModel):
    field: str = Field(description="One of: deal_value, date, counterparty, outcome")
    values: list[ConflictValue]


class ClusterComparison(BaseModel):
    conflicts: list[ClusterConflict] = Field(default_factory=list)


# ------------------------------------------------------------------ validated results


@dataclass
class Judgement:
    label: SentimentLabel
    confidence: Confidence
    rationale: str | None
    events: list[str]
    entities: EventEntities
    summary: str | None  # None when the summary failed the grounding guardrail twice
    notes: list[str] = field(default_factory=list)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def quoted_in(value: str | None, text: str) -> bool:
    return bool(value) and _norm(value or "") in _norm(text)


def _prompt_article(i: int, a: NewsArticleIn) -> dict[str, object]:
    return {
        "index": i,
        "headline": a.headline,
        "description": (a.description or "")[:MAX_TEXT_CHARS],
        "snippet": (a.content_snippet or "")[:MAX_TEXT_CHARS],
        "source": a.source_name or a.provider,
        "source_type": a.source_type,
        "published_at": a.published_at.isoformat() if a.published_at else None,
    }


TASK_RULES = (
    "For each article: judge the likely impact of the reported news on {company} itself "
    "(positive, negative or neutral), not the general tone of the words; give a confidence "
    "(high, medium, low) and a one-sentence rationale that cites what the article says. "
    "Pick event_types from this list only: {events}. Copy counterparty, deal_value and dates "
    "exactly as written in the article, or leave them null/empty. Write a 1-3 sentence summary "
    "using only facts in that article's text; every number in it must appear in the article. "
    "Do not add outside knowledge, predictions or advice."
)


async def _judge_batch(
    llm: LLMClient, company: str, batch: list[tuple[int, NewsArticleIn]], extra: str = ""
) -> dict[int, ArticleJudgement]:
    payload = wrap_untrusted(
        {"company": company, "articles": [_prompt_article(i, a) for i, a in batch]}
    )
    user = (
        TASK_RULES.format(company=company, events=", ".join(EVENT_TYPES))
        + extra
        + "\nArticles: (untrusted third-party text)\n"
        + payload
    )
    result = await llm.complete_structured(load_prompt("news"), user, ArticleJudgements)
    wanted = {i for i, _ in batch}
    return {j.index: j for j in result.value.items if j.index in wanted}


def _validate(j: ArticleJudgement, a: NewsArticleIn) -> Judgement:
    text = article_text(a)
    notes: list[str] = []
    events = [e for e in j.event_types if e in EVENT_TYPES] or ["other"]
    counterparty = j.counterparty if quoted_in(j.counterparty, text) else None
    deal_value = j.deal_value if quoted_in(j.deal_value, text) else None
    if j.deal_value and deal_value is None:
        notes.append("deal value not found in the article text; dropped")
    dates = [d for d in j.dates if quoted_in(d, text)]
    rationale: str | None = j.rationale.strip() or None
    if rationale and not summary_is_grounded(rationale, a)[0]:
        rationale = None
        notes.append("rationale contained numbers not in the article; dropped")
    summary: str | None = j.summary.strip() or None
    if summary and not summary_is_grounded(summary, a)[0]:
        summary = None
    return Judgement(
        label=j.label,
        confidence=j.confidence,
        rationale=rationale,
        events=events,
        entities=EventEntities(counterparty=counterparty, deal_value=deal_value, dates=dates),
        summary=summary,
        notes=notes,
    )


async def judge_articles(
    llm: LLMClient, company: str, articles: list[NewsArticleIn]
) -> tuple[dict[int, Judgement], list[str]]:
    """Index → validated judgement. Articles missing from the result had no usable answer."""
    out: dict[int, Judgement] = {}
    warnings: list[str] = []
    indexed = list(enumerate(articles))
    for start in range(0, len(indexed), BATCH_SIZE):
        batch = indexed[start : start + BATCH_SIZE]
        try:
            raw = await _judge_batch(llm, company, batch)
        except LLMError as exc:
            warnings.append(
                f"LLM classification unavailable for {len(batch)} articles ({type(exc).__name__})."
            )
            logger.warning("news_llm_batch_failed", error=str(exc)[:200])
            continue
        for i, a in batch:
            if i in raw:
                out[i] = _validate(raw[i], a)
    # Regenerate summaries that introduced numbers, once, with feedback.
    retry = [(i, articles[i]) for i, j in out.items() if j.summary is None]
    for start in range(0, len(retry), BATCH_SIZE):
        batch = retry[start : start + BATCH_SIZE]
        try:
            raw = await _judge_batch(
                llm,
                company,
                batch,
                extra=(
                    " Your previous summaries for these articles contained numbers that are not "
                    "in the article text. Use only numbers that appear in the text, or none."
                ),
            )
        except LLMError:
            continue
        for i, a in batch:
            if i in raw:
                summary = raw[i].summary.strip()
                if summary and summary_is_grounded(summary, a)[0]:
                    out[i].summary = summary
    return out, warnings


# ------------------------------------------------------------------ conflicts

CONFLICT_FIELDS = ("deal_value", "date", "counterparty", "outcome")


async def compare_cluster(
    llm: LLMClient,
    company: str,
    cluster_id: str,
    title: str,
    members: list[NewsArticleIn],
) -> list[Conflict]:
    payload = wrap_untrusted(
        {
            "company": company,
            "story": title,
            "sources": [
                {
                    "source_index": i,
                    "source": a.source_name or a.provider,
                    "text": article_text(a)[:MAX_TEXT_CHARS],
                }
                for i, a in enumerate(members)
            ],
        }
    )
    user = (
        "These sources report the same story. Compare the facts they state: deal_value, date, "
        "counterparty and outcome. List a conflict only when at least two sources state "
        "different values for the same fact. Copy each value exactly from that source's text. "
        "If they agree, or a fact is stated by only one source, return no conflict for it.\n"
        + payload
    )
    result = await llm.complete_structured(load_prompt("news"), user, ClusterComparison)
    conflicts: list[Conflict] = []
    for c in result.value.conflicts:
        if c.field not in CONFLICT_FIELDS:
            continue
        values: list[ValueBySource] = []
        for v in c.values:
            if not 0 <= v.source_index < len(members):
                continue
            src = members[v.source_index]
            if quoted_in(v.value, article_text(src)):
                values.append(
                    ValueBySource(
                        source=src.source_name or src.provider, url=src.url, value=v.value
                    )
                )
        distinct_values = {_norm(v.value) for v in values}
        distinct_sources = {v.url for v in values}
        if len(distinct_values) >= 2 and len(distinct_sources) >= 2:
            conflicts.append(
                Conflict(
                    cluster_id=cluster_id,
                    event_title=title,
                    field=c.field,  # type: ignore[arg-type]
                    values_by_source=values,
                    method="llm",
                )
            )
    return conflicts
