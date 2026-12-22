"""The executive summary: written here (Module 8), from the ConsolidatedResearch only.

Deterministic themes and coverage, then an optional LLM text limited to those findings: every
number must already be in the data and advice or prediction wording is rejected, in which case
the template text is used.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common.schemas import DISCLAIMER
from app.llm.client import LLMClient
from app.llm.guardrails import extract_numbers, narrate
from app.llm.prompts import load_prompt
from app.llm.untrusted import wrap_untrusted
from app.supervisor.conflicts import ResearchConflict
from app.supervisor.consolidate import ConsolidatedResearch, UnavailableSection

from .synthesis import Coverage, ThemeGroup, coverage, merge_findings

# Advice / prediction language the executive summary must not contain (percentages are fine
# here: they restate stored metrics and pass the number guardrail).
ADVICE = re.compile(
    r"\b(buy|sell|hold|accumulate|recommend\w*|price target|target price|undervalued|overvalued"
    r"|will (?:rise|fall|increase|decrease|outperform|underperform)|should invest)\b",
    re.IGNORECASE,
)
DISCLAIMER_SENTENCE = "This summary describes past data and is not investment advice."


class ReportSummary(BaseModel):
    company: str
    executive_summary: str
    summary_method: Literal["llm", "template"] = "template"
    themes: list[ThemeGroup] = Field(default_factory=list)
    coverage: Coverage
    conflicts: list[ResearchConflict] = Field(default_factory=list)
    unavailable_sections: list[UnavailableSection] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: datetime
    disclaimer: str = DISCLAIMER


def _payload(groups: list[ThemeGroup], cov_text: str, n_conflicts: int) -> str:
    data = {
        "coverage": cov_text,
        "conflicts_listed": n_conflicts,
        "themes": [
            {
                "theme": g.label,
                "available": g.available,
                "reason": g.reason,
                "findings": [
                    {
                        "title": f.title,
                        "detail": f.detail,
                        "direction": f.direction,
                        "confidence": f.confidence,
                        "agents": f.agents,
                        "metrics": {e.ref: e.value for e in f.evidence if e.kind == "metric"},
                    }
                    for f in g.findings
                ],
            }
            for g in groups
        ],
    }
    # Finding titles can quote news headlines: pass them as untrusted data.
    return wrap_untrusted(json.loads(json.dumps(data, default=str)))


def allowed_numbers(doc: ConsolidatedResearch, groups: list[ThemeGroup]) -> list[float | None]:
    """Stored metric values plus the numbers already written into the merged findings."""
    nums: list[float | None] = [m.value for out in doc.outputs().values() for m in out.metrics]
    for g in groups:
        for f in g.findings:
            nums += [v for _, v in extract_numbers(f"{f.title} {f.detail}")]
            nums += [e.value for e in f.evidence]
    return nums


def template_summary(
    company: str, groups: list[ThemeGroup], cov: Coverage, n_conflicts: int
) -> str:
    parts = [
        f"Research summary for {company}: {len(cov.succeeded)} of "
        f"{len(cov.succeeded) + len(cov.failed)} requested agents produced results."
    ]
    if cov.failed:
        parts.append("Not available: " + ", ".join(a.replace("_", " ") for a in cov.failed) + ".")
    for g in groups:
        if not g.findings:
            continue
        top = sorted(g.findings, key=lambda f: {"high": 0, "medium": 1, "low": 2}[f.confidence])[:2]
        parts.append(f"{g.label}: " + "; ".join(f.title for f in top) + ".")
    if n_conflicts:
        parts.append(
            f"{n_conflicts} conflicting signal(s) between agents or sources are listed side by side."
        )
    parts.append("These findings describe past data and are not predictions or advice.")
    return " ".join(parts)


async def write_summary(doc: ConsolidatedResearch, llm: LLMClient | None) -> ReportSummary:
    groups, cov = merge_findings(doc), coverage(doc)
    n_conflicts = len(doc.conflicts)
    total = len(cov.succeeded) + len(cov.failed)
    template = template_summary(doc.company, groups, cov, n_conflicts)
    cov_text = (
        f"{len(cov.succeeded)} of {total} agents succeeded; "
        f"not available: {', '.join(cov.failed) or 'none'}"
    )
    narration = await narrate(
        llm,
        system=load_prompt("report"),
        user=(
            "Write an executive summary (4-6 sentences) of the merged findings below, theme by "
            "theme. Use only these findings; mention themes that are not available. Mention "
            "that conflicting signals are listed separately when there are any. No "
            f"recommendations. End with: '{DISCLAIMER_SENTENCE}' Findings:\n"
            + _payload(groups, cov_text, n_conflicts)
        ),
        allowed_numbers=[*allowed_numbers(doc, groups), len(cov.succeeded), total, n_conflicts],
        template_text=template,
    )
    text, used_llm, warnings = narration.text, narration.llm_used, list(narration.warnings)
    if used_llm and ADVICE.search(text):
        text, used_llm = template, False
        warnings.append("LLM summary used advice or prediction language; template text used.")
    return ReportSummary(
        company=doc.company,
        executive_summary=text,
        summary_method="llm" if used_llm else "template",
        themes=groups,
        coverage=cov,
        conflicts=doc.conflicts,
        unavailable_sections=doc.unavailable_sections,
        warnings=[*doc.warnings, *warnings],
        generated_at=datetime.now(UTC),
    )
