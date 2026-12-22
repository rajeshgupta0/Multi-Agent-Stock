"""Short plain-language text per section.

The LLM only rewords statements that are already in the section: numbers are checked against
them, and advice or prediction wording is rejected. Without an LLM, or when a check fails, the
agent's own stored summary is used.
"""

from __future__ import annotations

import asyncio

from app.llm.client import LLMClient
from app.llm.guardrails import extract_numbers, narrate
from app.llm.prompts import load_prompt
from app.llm.untrusted import wrap_untrusted
from app.supervisor.consolidate import ConsolidatedResearch

from .models import Section, SectionId
from .summary import ADVICE

AGENT_OF: dict[SectionId, str] = {
    "fundamental_analysis": "fundamental",
    "technical_analysis": "technical",
    "news_and_sentiment": "news",
    "risk_assessment": "risk",
}


async def _explain(section: Section, doc: ConsolidatedResearch, llm: LLMClient | None) -> list[str]:
    out = getattr(doc, AGENT_OF[section.id])
    template = out.summary_text
    lines = [f"[{s.topic}] {s.text}" for s in section.statements]
    lines += [f"[News] {n.headline}: {n.summary} (sentiment: {n.sentiment})" for n in section.news]
    allowed: list[float | None] = [v for line in lines for _, v in extract_numbers(line)]
    allowed += [ref.value for s in section.statements for ref in s.values]
    result = await narrate(
        llm,
        system=load_prompt("report"),
        user=(
            f"Explain the section '{section.title}' in 2-4 plain sentences for a non-expert. "
            "Use only the statements below. Add no facts, sources or numbers of your own, and "
            "mention what is not available. Statements:\n" + wrap_untrusted(lines)
        ),
        allowed_numbers=allowed,
        template_text=template,
    )
    text, used, warnings = result.text, result.llm_used, list(result.warnings)
    if used and ADVICE.search(text):
        text, used = template, False
        warnings.append("LLM text used advice or prediction language; template text used.")
    section.explanation = text or None
    section.explanation_method = ("llm" if used else "template") if text else None
    return [f"{section.title}: {w}" for w in warnings]


async def explain_sections(
    sections: list[Section], doc: ConsolidatedResearch, llm: LLMClient | None
) -> list[str]:
    """Fill `explanation` in place; returns warnings."""
    todo = [s for s in sections if s.id in AGENT_OF and s.status != "unavailable"]
    found = await asyncio.gather(*(_explain(s, doc, llm) for s in todo))
    return [w for group in found for w in group]
