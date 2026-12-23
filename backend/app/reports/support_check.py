"""Automated check: does the cited source support the statement?

An LLM compares each sampled fact with the text stored for the source it cites (the headline and
summary of an article; a news source without stored text cannot be checked). This is an automated
check, not a human review, and it never changes a report."""

from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import BaseModel

from app.llm.client import LLMClient, LLMError
from app.llm.untrusted import UNTRUSTED_RULE, wrap_untrusted

from .models import ResearchReportDoc

LABEL = "Automated check by an AI model, not a human review."
Verdict = Literal["yes", "partly", "no"]
SYSTEM = (
    "You check citations in a research report. For each item, answer whether the source text "
    "supports the statement: 'yes' (fully), 'partly', or 'no'. Judge only from the given source "
    "text, never from your own knowledge. " + UNTRUSTED_RULE
)


class _Answer(BaseModel):
    id: int
    verdict: Verdict


class _Answers(BaseModel):
    answers: list[_Answer]


class SupportResult(BaseModel):
    sampled: int
    judged: int
    verdicts: dict[str, int]
    supported_share: float | None  # 'yes' divided by judged
    note: str


def sample_facts(doc: ResearchReportDoc, limit: int = 20) -> list[tuple[str, str]]:
    """(statement, stored source text) for facts that cite an article."""
    stored: dict[str, str] = {}
    for section in doc.sections:
        for n in section.news:
            stored[n.source_id] = f"{n.headline}. {n.summary}"
    pairs = []
    for section in doc.sections:
        for st in section.statements:
            texts = [stored[i] for i in st.source_ids if i in stored]
            # Counts such as "3 articles" cite every article: no single text can support them.
            if st.kind == "fact" and texts:
                pairs.append((st.text, "\n".join(texts)))
    return pairs[:limit]


async def check_support(pairs: list[tuple[str, str]], llm: LLMClient | None) -> SupportResult:
    def result(verdicts: Counter[str], note: str) -> SupportResult:
        judged = sum(verdicts.values())
        return SupportResult(
            sampled=len(pairs),
            judged=judged,
            verdicts=dict(verdicts),
            supported_share=verdicts["yes"] / judged if judged else None,
            note=note,
        )

    if not pairs:
        return result(Counter(), "No fact statement cites an article with stored text.")
    if llm is None:
        return result(Counter(), "Not run: no LLM is configured (LLM_API_KEY).")
    items = [{"id": i, "statement": s, "source_text": t} for i, (s, t) in enumerate(pairs)]
    try:
        reply = await llm.complete_structured(SYSTEM, wrap_untrusted({"items": items}), _Answers)
    except LLMError as exc:
        return result(Counter(), f"Not run: the LLM call failed ({type(exc).__name__}).")
    by_id = {a.id: a.verdict for a in reply.value.answers if 0 <= a.id < len(pairs)}
    return result(Counter(by_id.values()), LABEL)
