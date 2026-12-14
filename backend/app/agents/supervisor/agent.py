"""Supervisor agent: deterministic synthesis + a guarded LLM executive summary."""

from __future__ import annotations

import json
import re
from typing import ClassVar

from app.agents.common.base import BaseAgent
from app.agents.registry import register_agent
from app.llm.client import LLMClient
from app.llm.guardrails import narrate
from app.llm.prompts import load_prompt
from app.llm.untrusted import wrap_untrusted

from . import synthesis
from .schemas import SupervisorInput, SupervisorOutput, ThemeGroup

# Advice / prediction language the executive summary must not contain (percentages are fine
# here: they restate stored metrics and pass the number guardrail).
ADVICE = re.compile(
    r"\b(buy|sell|hold|accumulate|recommend\w*|price target|target price|undervalued|overvalued"
    r"|will (?:rise|fall|increase|decrease|outperform|underperform)|should invest)\b",
    re.IGNORECASE,
)
DISCLAIMER_SENTENCE = "This summary describes past data and is not investment advice."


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


@register_agent
class SupervisorAgent(BaseAgent[SupervisorInput, SupervisorOutput]):
    name: ClassVar[str] = "supervisor"
    version: ClassVar[str] = "1.0.0"
    description: ClassVar[str] = (
        "Merges the Fundamental, Technical, News & Sentiment and Risk outputs into themed "
        "findings with evidence links, carries every conflict, reports agent coverage, and "
        "writes an executive summary restricted to those findings."
    )
    input_model = SupervisorInput
    output_model = SupervisorOutput

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm

    async def _run(self, x: SupervisorInput) -> SupervisorOutput:
        groups = synthesis.merge_findings(x)
        cov = synthesis.coverage(x)
        cross = list(x.risk.cross_agent_conflicts) if x.risk else []
        news_conflicts = list(x.news.conflicts) if x.news else []
        n_conflicts = len(cross) + len(news_conflicts)
        template = synthesis.template_summary(x.company_name, groups, cov, n_conflicts)
        cov_text = (
            f"{len(cov.succeeded)} of {len(cov.succeeded) + len(cov.failed)} agents succeeded; "
            f"not available: {', '.join(cov.failed) or 'none'}"
        )
        allowed = synthesis.allowed_numbers(x, groups)
        allowed += [len(cov.succeeded), len(cov.succeeded) + len(cov.failed), n_conflicts]
        narration = await narrate(
            self.llm,
            system=load_prompt("supervisor"),
            user=(
                "Write an executive summary (4-6 sentences) of the merged findings below, theme by "
                "theme. Use only these findings; mention themes that are not available. Mention "
                "that conflicting signals are listed separately when there are any. No "
                f"recommendations. End with: '{DISCLAIMER_SENTENCE}' Findings:\n"
                + _payload(groups, cov_text, n_conflicts)
            ),
            allowed_numbers=allowed,
            template_text=template,
        )
        text, method, warnings = (
            narration.text,
            "llm" if narration.llm_used else "template",
            list(narration.warnings),
        )
        if narration.llm_used and ADVICE.search(text):
            text, method = template, "template"
            warnings.append("LLM summary used advice or prediction language; template text used.")

        provenance = []
        seen: set[tuple[str, str | None]] = set()
        for out in synthesis.outputs(x).values():
            for p in out.provenance if out else []:
                key = (p.source, p.source_url)
                if key not in seen:
                    seen.add(key)
                    provenance.append(p)
        gaps = [g for out in synthesis.outputs(x).values() if out for g in out.data_gaps]
        status = "completed" if not cov.failed else ("failed" if not cov.succeeded else "partial")
        return SupervisorOutput(
            agent_name=self.name,
            agent_version=self.version,
            security=x.security,
            analysis_period=x.analysis_period,
            company_name=x.company_name,
            inputs_summary={
                "requested_agents": x.requested_agents,
                "succeeded": cov.succeeded,
                "failed": cov.failed,
            },
            findings=[],
            summary_text=text,
            executive_summary=text,
            summary_method=method,  # type: ignore[arg-type]
            themes=groups,
            cross_agent_conflicts=cross,
            news_conflicts=news_conflicts,
            coverage=cov,
            data_gaps=gaps,
            warnings=warnings,
            provenance=provenance,
            status=status,  # type: ignore[arg-type]
            llm_used=narration.llm_used and method == "llm",
            error=None if cov.succeeded else "no agent produced results",
        )
