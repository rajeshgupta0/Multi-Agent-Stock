"""News & Sentiment agent: per-article sentiment (FinBERT + LLM), events, grounded summaries,
corporate events with conflict detection, and a recency-weighted aggregate.

Numbers (counts, shares, the score, the timeline) are computed in Python. The LLM judges
impact, extracts entities quoted from the text and writes summaries that are checked against
the source text. See docs/agents.md and docs/calculations.md → "News sentiment".
"""

from __future__ import annotations

from typing import ClassVar

import structlog

from app.agents.common.base import BaseAgent
from app.agents.common.schemas import DataGap, Finding, MetricValue, Provenance
from app.agents.news_sentiment import analysis as an
from app.agents.news_sentiment.events import detect_events, reliability
from app.agents.news_sentiment.finbert import SentimentScorer
from app.agents.news_sentiment.llm_tasks import Judgement, compare_cluster, judge_articles
from app.agents.news_sentiment.schemas import (
    ArticleAnalysis,
    ArticleFlag,
    ArticleOut,
    Conflict,
    EventEntities,
    FinbertScores,
    NewsArticleIn,
    NewsSentimentInput,
    NewsSentimentOutput,
    SentimentAggregate,
)
from app.agents.registry import register_agent
from app.core.config import get_settings
from app.llm.client import LLMClient, LLMError
from app.llm.guardrails import narrate
from app.llm.prompts import load_prompt
from app.llm.untrusted import wrap_untrusted

logger = structlog.get_logger(__name__)

DISCLAIMER_SENTENCE = "Sentiment describes the tone of past coverage and is not a prediction."
MAX_LLM_CLUSTERS = 10  # conflict checks per run (multi-source stories, newest first)


def scoring_text(a: NewsArticleIn) -> str:
    return f"{a.headline}. {a.description}" if a.description else a.headline


@register_agent
class NewsSentimentAgent(BaseAgent[NewsSentimentInput, NewsSentimentOutput]):
    name: ClassVar[str] = "news_sentiment"
    version: ClassVar[str] = "1.0.0"
    description: ClassVar[str] = (
        "Classifies recent news and official announcements by impact on the company "
        "(FinBERT + LLM), detects corporate events and conflicting reports, and aggregates a "
        "recency-weighted sentiment score."
    )
    input_model = NewsSentimentInput
    output_model = NewsSentimentOutput

    def __init__(
        self, llm: LLMClient | None = None, finbert: SentimentScorer | None = None
    ) -> None:
        self.llm = llm
        self.finbert = finbert
        # SENTIMENT_ENGINE=finbert: the LLM still summarises and finds events, FinBERT labels.
        self.llm_labels = get_settings().sentiment_engine != "finbert"

    def engines_signature(self) -> str:
        """Cached analyses are reused only when produced by the same engines."""
        llm = self.llm.model if self.llm else "none"
        return f"{self.version}|finbert={'on' if self.finbert else 'off'}|llm={llm}" + (
            "" if self.llm_labels else "|labels=finbert"
        )

    async def _run(self, agent_input: NewsSentimentInput) -> NewsSentimentOutput:
        articles = agent_input.articles
        output = NewsSentimentOutput(
            agent_name=self.name,
            agent_version=self.version,
            security=agent_input.security,
            analysis_period=agent_input.analysis_period,
            window_days=agent_input.window_days,
            news_available=bool(articles),
            news_reason=agent_input.news_reason,
            inputs_summary={
                "articles": len(articles),
                "window_days": agent_input.window_days,
                "as_of": agent_input.as_of.isoformat(),
                "company": agent_input.company_name,
            },
        )
        gaps = [
            DataGap(field="news_source", reason=g, impact="items from this source are missing")
            for g in agent_input.source_gaps
        ]
        warnings: list[str] = []
        output.methods = {
            "finbert": "used" if self.finbert else "unavailable",
            "llm": f"used ({self.llm.model})" if self.llm else "not configured",
        }
        if self.finbert is None:
            gaps.append(
                DataGap(
                    field="finbert",
                    reason="FinBERT is not available",
                    impact="sentiment relies on the LLM only; no model cross-check",
                )
            )
        if self.llm is None:
            gaps.append(
                DataGap(
                    field="llm",
                    reason="no LLM configured",
                    impact="FinBERT labels only; keyword event detection; extractive summaries; "
                    "conflicts checked on stated amounts only",
                )
            )

        if not articles:
            gaps.append(
                DataGap(
                    field="articles",
                    reason=agent_input.news_reason or "no relevant articles found",
                    impact="no sentiment can be computed",
                )
            )
            output.aggregate = an.aggregate([], agent_input.as_of)
            output.metrics = self._metrics(output.aggregate, 0, 0)
            output.data_gaps = gaps
            output.status = "partial"
            output.summary_text = (
                f"No relevant news about {agent_input.company_name} was found in the last "
                f"{agent_input.window_days} days"
                + (f" ({agent_input.news_reason})." if agent_input.news_reason else ".")
                + f" {DISCLAIMER_SENTENCE}"
            )
            return output

        # ---- per-article scoring (only articles without a reusable cached analysis)
        todo = [a for a in articles if a.cached is None]
        finbert_scores: dict[int, FinbertScores | None] = {}
        finbert_ok = self.finbert is not None
        if self.finbert is not None and todo:
            try:
                scores = await self.finbert.score([scoring_text(a) for a in todo])
                finbert_scores = dict(enumerate(scores))
            except Exception as exc:  # model download / inference failure → recorded gap
                finbert_ok = False
                warnings.append(f"FinBERT failed ({type(exc).__name__}); LLM sentiment only.")
                gaps.append(
                    DataGap(
                        field="finbert",
                        reason=f"FinBERT failed: {type(exc).__name__}",
                        impact="no model cross-check",
                    )
                )
        judgements: dict[int, Judgement] = {}
        llm_ok = self.llm is not None
        if self.llm is not None and todo:
            judgements, llm_warnings = await judge_articles(
                self.llm, agent_input.company_name, todo
            )
            warnings.extend(llm_warnings)
            if not judgements:
                llm_ok = False

        analyses: dict[str, tuple[ArticleAnalysis, bool]] = {}
        for i, a in enumerate(todo):
            analyses[str(a.id)] = (
                self._analyse(a, finbert_scores.get(i), judgements.get(i), finbert_ok, llm_ok),
                False,
            )
        for a in articles:
            if a.cached is not None:
                analyses[str(a.id)] = (a.cached, True)

        outs = [self._article_out(a, *analyses[str(a.id)]) for a in articles]
        inputs = {str(a.id): a for a in articles}

        # ---- conflicts (rule-based always; LLM comparison on multi-source stories)
        conflicts: list[Conflict] = []
        clusters = an.group_clusters(outs)
        multi = [
            (key, members)
            for key, members in clusters.items()
            if len(members) > 1 and an.distinct_sources(members) > 1
        ]
        multi.sort(key=lambda km: max(an.article_time(m) for m in km[1]), reverse=True)
        for key, members in multi:
            conflicts.extend(an.rule_conflicts(key, members, inputs))
        if self.llm is not None:
            for key, members in multi[:MAX_LLM_CLUSTERS]:
                try:
                    found = await compare_cluster(
                        self.llm,
                        agent_input.company_name,
                        key,
                        members[0].headline,
                        [inputs[str(m.id)] for m in members],
                    )
                except LLMError as exc:
                    warnings.append(
                        f"LLM conflict check failed for one story ({type(exc).__name__})."
                    )
                    continue
                have = {(c.cluster_id, c.field) for c in conflicts}
                conflicts.extend(c for c in found if (c.cluster_id, c.field) not in have)
            if len(multi) > MAX_LLM_CLUSTERS:
                warnings.append(
                    f"LLM conflict check ran on the {MAX_LLM_CLUSTERS} most recent multi-source "
                    "stories; older ones were checked on stated amounts only."
                )

        output.articles = sorted(outs, key=an.article_time, reverse=True)
        output.conflicts = conflicts
        output.corporate_events = an.build_events(outs, conflicts, inputs)
        output.aggregate = an.aggregate(outs, agent_input.as_of)
        output.timeline = an.timeline(outs)
        output.metrics = self._metrics(
            output.aggregate, len(output.corporate_events), len(conflicts)
        )
        output.findings = self._findings(output)
        output.provenance = [
            Provenance(
                source=a.source_name or a.provider,
                source_url=a.url,
                retrieved_at=a.retrieved_at,
                as_of_date=a.published_at.date() if a.published_at else None,
            )
            for a in articles
        ]
        unscored = output.aggregate.counts["unavailable"]
        if unscored:
            gaps.append(
                DataGap(
                    field="sentiment",
                    reason=f"{unscored} article(s) could not be scored",
                    impact="excluded from counts, shares and the score",
                )
            )
        output.data_gaps = gaps
        output.warnings = warnings
        output.status = "partial" if unscored else "completed"
        output.llm_used = bool(judgements)

        narration = await narrate(
            self.llm,
            system=load_prompt("news"),
            user=(
                "Summarise the tone of this company's recent coverage in 2-4 plain sentences: the "
                "counts, the recency-weighted score and the main corporate events, and mention any "
                f"conflicting reports. End with: '{DISCLAIMER_SENTENCE}' Data:\n" + _payload(output)
            ),
            allowed_numbers=_allowed(output),
            template_text=template_text(output),
        )
        output.summary_text = narration.text
        output.llm_used = output.llm_used or narration.llm_used
        output.warnings.extend(narration.warnings)
        return output

    # ------------------------------------------------------------------ helpers

    def _analyse(
        self,
        a: NewsArticleIn,
        finbert: FinbertScores | None,
        j: Judgement | None,
        finbert_ok: bool,
        llm_ok: bool,
    ) -> ArticleAnalysis:
        label, confidence, method, flags = an.combine_sentiment(
            finbert,
            j.label if j and self.llm_labels else None,
            j.confidence if j and self.llm_labels else None,
        )
        flags = list(flags)
        if not finbert_ok or finbert is None:
            flags.append("finbert_unavailable")
        if j is None:
            flags.append("llm_unavailable")
        if reliability(a) == "low":
            flags.append("low_reliability_source")
        if j is not None:
            if j.summary:
                summary, summary_method = j.summary, "llm"
            else:
                summary, summary_method = a.headline, "headline"
                flags.append("summary_fallback")
            events = j.events
            entities = j.entities
            rationale = j.rationale
        else:
            summary, summary_method = an.extractive_summary(a)
            events = detect_events(a)
            entities = EventEntities()
            rationale = (
                f"FinBERT classified the headline and description as {finbert.label}."
                if finbert is not None and method == "finbert"
                else None
            )
        return ArticleAnalysis(
            sentiment=label,
            confidence=confidence,
            method=method,
            rationale=rationale,
            finbert=finbert,
            llm_label=j.label if j else None,
            llm_confidence=j.confidence if j else None,
            events=events,  # type: ignore[arg-type]
            entities=entities,
            summary=summary,
            summary_method=summary_method,  # type: ignore[arg-type]
            flags=_dedupe(flags),
        )

    @staticmethod
    def _article_out(a: NewsArticleIn, x: ArticleAnalysis, cached: bool) -> ArticleOut:
        return ArticleOut(
            id=a.id,
            headline=a.headline,
            summary=x.summary,
            summary_method=x.summary_method,
            url=a.url,
            source_name=a.source_name,
            source_type=a.source_type,
            provider=a.provider,
            published_at=a.published_at,
            retrieved_at=a.retrieved_at,
            sentiment=x.sentiment,
            confidence=x.confidence,
            method=x.method,
            rationale=x.rationale,
            finbert=x.finbert,
            llm_label=x.llm_label,
            llm_confidence=x.llm_confidence,
            events=x.events,
            entities=x.entities,
            flags=x.flags,
            cluster_id=a.cluster_id,
            from_cache=cached,
        )

    @staticmethod
    def _metrics(agg: SentimentAggregate, events: int, conflicts: int) -> list[MetricValue]:
        def m(
            name: str, value: float | None, unit: str, formula: str, reason: str | None = None
        ) -> MetricValue:
            return MetricValue(
                name=name,
                value=value,
                unit=unit,
                formula=formula,
                status="ok" if value is not None else "unavailable",
                reason=None if value is not None else (reason or "no scored articles"),
            )

        out = [
            m(
                "article_count",
                float(agg.article_count),
                "articles",
                "relevant articles in the window",
            ),
            m(
                "scored_count",
                float(agg.scored_count),
                "articles",
                "articles with a sentiment label",
            ),
        ]
        for label in ("positive", "negative", "neutral"):
            out.append(
                m(
                    f"{label}_count",
                    float(agg.counts[label]),
                    "articles",
                    f"articles labelled {label}",
                )
            )
            out.append(
                m(f"{label}_share", agg.shares[label], "ratio", f"{label}_count / scored_count")
            )
        out.append(
            m(
                "sentiment_score",
                agg.recency_weighted_score,
                "score (-1 to 1)",
                "Σ w·s / Σ w; s = +1/0/−1; w = 0.5^(age_days/half_life) / cluster_size",
            )
        )
        out.append(m("half_life_days", agg.half_life_days, "days", "recency half-life"))
        out.append(m("corporate_events", float(events), "events", "one per story cluster"))
        out.append(
            m("conflicts", float(conflicts), "conflicts", "facts that differ across sources")
        )
        return out

    @staticmethod
    def _findings(o: NewsSentimentOutput) -> list[Finding]:
        findings: list[Finding] = []
        agg = o.aggregate
        if agg and agg.recency_weighted_score is not None:
            s = agg.recency_weighted_score
            tone = (
                "positive"
                if s > 0.2
                else "negative"
                if s < -0.2
                else "neutral"
                if abs(s) <= 0.05
                else "mixed"
            )
            findings.append(
                Finding(
                    id="coverage_tone",
                    title=f"Recent coverage tone: {tone}",
                    detail=agg.score_explanation,
                    direction=tone,  # type: ignore[arg-type]
                    evidence=[
                        "sentiment_score",
                        "positive_count",
                        "negative_count",
                        "neutral_count",
                    ],
                    confidence="medium" if agg.scored_count >= 5 else "low",
                )
            )
        for c in o.conflicts:
            findings.append(
                Finding(
                    id=f"conflict_{c.cluster_id}_{c.field}",
                    title=f"Conflicting reports on {c.field.replace('_', ' ')}",
                    detail=f"Sources disagree about '{c.event_title}'.",
                    direction="mixed",
                    evidence=[v.url for v in c.values_by_source],
                    confidence="medium",
                )
            )
        official = [
            e for e in o.corporate_events if e.official_confirmed and e.event_type != "other"
        ]
        for e in official[:5]:
            findings.append(
                Finding(
                    id=f"official_{e.cluster_id}",
                    title=f"Official: {e.event_type.replace('_', ' ')}",
                    detail=e.title,
                    direction="neutral",
                    evidence=[s.url for s in e.sources],
                    confidence="high",
                )
            )
        return findings


def _dedupe(flags: list[ArticleFlag]) -> list[ArticleFlag]:
    seen: list[ArticleFlag] = []
    for f in flags:
        if f not in seen:
            seen.append(f)
    return seen


def _payload(o: NewsSentimentOutput) -> str:
    agg = o.aggregate
    # Event titles and stories come from headlines: third-party text.
    return wrap_untrusted(
        {
            "window_days": o.window_days,
            "counts": agg.counts if agg else None,
            "recency_weighted_score": agg.recency_weighted_score if agg else None,
            "half_life_days": agg.half_life_days if agg else None,
            "events": [
                {
                    "type": e.event_type,
                    "title": e.title,
                    "confirmation": e.confirmation,
                    "verification": e.verification,
                }
                for e in o.corporate_events[:8]
            ],
            "conflicts": [{"field": c.field, "story": c.event_title} for c in o.conflicts],
        }
    )


def _allowed(o: NewsSentimentOutput) -> list[float | None]:
    nums: list[float | None] = [m.value for m in o.metrics]
    if o.window_days:
        nums.append(float(o.window_days))
    nums.extend([1.0, -1.0, 0.0])
    if o.aggregate and o.aggregate.recency_weighted_score is not None:
        nums.append(round(o.aggregate.recency_weighted_score, 2))
    for m in o.metrics:
        if m.unit == "ratio" and m.value is not None:
            nums.append(m.value * 100)
    return nums


def template_text(o: NewsSentimentOutput) -> str:
    agg = o.aggregate
    if agg is None or agg.scored_count == 0:
        return (
            f"{agg.article_count if agg else 0} relevant article(s) were found, but none could be "
            f"scored for sentiment. {DISCLAIMER_SENTENCE}"
        )
    c = agg.counts
    parts = [
        f"Of {agg.scored_count} scored article(s) in the last {o.window_days} days, "
        f"{c['positive']} were positive, {c['negative']} negative and {c['neutral']} neutral."
    ]
    if agg.recency_weighted_score is not None:
        parts.append(
            f"The recency-weighted sentiment score is {agg.recency_weighted_score:.2f} on a scale "
            "from -1 to 1."
        )
    official = sum(1 for e in o.corporate_events if e.official_confirmed)
    if official:
        parts.append(f"{official} reported event(s) are confirmed by an official announcement.")
    if o.conflicts:
        parts.append(
            f"Sources disagree on {len(o.conflicts)} reported fact(s); see the conflicts list."
        )
    parts.append(DISCLAIMER_SENTENCE)
    return " ".join(parts)
