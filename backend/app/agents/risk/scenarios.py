"""Alternative scenarios: 2-3 qualitative "if … then …" descriptions built ONLY from the risk
flags, conflicts and events given. No probabilities, price targets or advice.

With an LLM, each scenario is validated: it must cite at least one provided id, introduce no
number that is not in the provided findings, and contain no probability, target or advice
language. Otherwise (or without an LLM) deterministic templates are used.
"""

from __future__ import annotations

import json
import re

import structlog
from pydantic import BaseModel, Field

from app.agents.risk.schemas import CrossAgentConflict, RiskFlag, Scenario
from app.llm.client import LLMClient, LLMError
from app.llm.guardrails import assert_no_new_numbers, extract_numbers
from app.llm.prompts import load_prompt

logger = structlog.get_logger(__name__)

MAX_SCENARIOS = 3
BANNED = re.compile(
    r"(%|\bprobab\w*|\bchance\b|\blikelihood\b|\bodds\b|\bprice target\b|\btarget price\b"
    r"|\bbuy\b|\bsell\b|\bhold\b|\brecommend\w*|\bwill (?:rise|fall|increase|decrease|outperform|underperform)\b)",
    re.IGNORECASE,
)

TEMPLATES: dict[str, tuple[str, str]] = {
    "declining_margins": (
        "If the margin decline continues",
        "If margins kept falling as they did in the latest annual figures, profitability measures "
        "would weaken further; if the decline reversed, this concern would ease.",
    ),
    "high_debt_to_equity": (
        "If debt stays high relative to equity",
        "If borrowing remained high relative to equity, the company would stay more exposed to "
        "higher financing costs; reducing debt would lower that exposure.",
    ),
    "low_interest_coverage": (
        "If interest coverage stays low",
        "If operating income continued to cover interest only narrowly, a fall in income or a rise "
        "in interest costs would put more pressure on the company's finances.",
    ),
    "negative_fcf": (
        "If free cash flow stays negative",
        "If the company kept spending more cash than its operations generate, it would rely more on "
        "existing cash or new funding; a return to positive free cash flow would reduce that need.",
    ),
    "negative_earnings": (
        "If losses continue",
        "If the company remained loss-making, earnings-based measures would stay unavailable or "
        "negative; a return to profit would change that picture.",
    ),
    "high_volatility": (
        "If price swings stay as large as in the past",
        "If the stock kept moving as much as it has historically, short-term price changes would "
        "remain large in both directions.",
    ),
    "severe_drawdown": (
        "If the stock stays below its earlier peak",
        "If prices remained below the earlier peak, the drawdown would persist; a recovery to the "
        "peak would close it.",
    ),
}


class ScenarioDraft(BaseModel):
    title: str
    description: str
    based_on: list[str] = Field(default_factory=list)


class ScenarioDrafts(BaseModel):
    scenarios: list[ScenarioDraft]


def template_scenarios(
    flags: list[RiskFlag], conflicts: list[CrossAgentConflict], events: list[dict[str, str]]
) -> list[Scenario]:
    out: list[Scenario] = []
    for e in events:
        if e.get("type") == "acquisition_merger" and len(out) < MAX_SCENARIOS:
            out.append(
                Scenario(
                    title="If the reported acquisition or merger closes",
                    description=(
                        f"News reports a deal ('{e['title']}'). If it closed, the company's size, debt "
                        "and business mix could change; if it did not, these reports would not apply. "
                        f"Status: {e.get('confirmation', 'unknown')}."
                    ),
                    based_on=[e["id"]],
                )
            )
            break
    for f in flags:
        if f.id in TEMPLATES and len(out) < MAX_SCENARIOS:
            title, text = TEMPLATES[f.id]
            out.append(Scenario(title=title, description=text, based_on=[f.id]))
    for c in conflicts:
        if len(out) >= MAX_SCENARIOS:
            break
        out.append(
            Scenario(
                title=f"If the signals keep pointing different ways ({c.title.lower()})",
                description=(
                    f"{c.finding_a.statement} {c.finding_b.statement} If both persisted, the picture "
                    "would remain mixed; a change in either would resolve the tension in one direction."
                ),
                based_on=[c.rule_id],
            )
        )
    return out


def _valid(d: ScenarioDraft, ids: set[str], allowed_numbers: list[float]) -> bool:
    text = f"{d.title} {d.description}"
    if not d.based_on or not set(d.based_on) <= ids:
        return False
    if BANNED.search(text):
        return False
    return assert_no_new_numbers(text, allowed_numbers).ok


async def generate_scenarios(
    llm: LLMClient | None,
    company: str,
    flags: list[RiskFlag],
    conflicts: list[CrossAgentConflict],
    events: list[dict[str, str]],
) -> tuple[list[Scenario], list[str]]:
    templates = template_scenarios(flags, conflicts, events)
    findings = (
        [{"id": f.id, "title": f.title, "detail": f.detail} for f in flags if not f.general]
        + [
            {
                "id": c.rule_id,
                "title": c.title,
                "detail": f"{c.finding_a.statement} {c.finding_b.statement}",
            }
            for c in conflicts
        ]
        + [
            {
                "id": e["id"],
                "title": e["title"],
                "detail": f"{e['type']}; {e.get('confirmation', '')}",
            }
            for e in events
        ]
    )
    if llm is None or not findings:
        return templates, []
    ids = {x["id"] for x in findings}
    allowed = [v for x in findings for _raw, v in extract_numbers(f"{x['title']} {x['detail']}")]
    user = (
        f"Write 2 or 3 short alternative scenarios for {company}, each of the form 'If … then …', "
        "using ONLY the findings below. Each scenario must list in based_on the ids of the findings "
        "it uses. Describe what would change qualitatively. Do not give probabilities, likelihoods, "
        "percentages, price targets, predictions of price direction, or any buy/sell/hold language. "
        "Do not add facts or numbers that are not in the findings.\nFindings:\n"
        + json.dumps(findings, ensure_ascii=False)
    )
    try:
        result = await llm.complete_structured(load_prompt("risk"), user, ScenarioDrafts)
    except LLMError as exc:
        logger.warning("risk_scenarios_llm_failed", error=str(exc)[:200])
        return templates, [f"LLM scenarios unavailable ({type(exc).__name__}); templates used."]
    good = [
        Scenario(
            title=d.title.strip(),
            description=d.description.strip(),
            based_on=d.based_on,
            method="llm",
        )
        for d in result.value.scenarios
        if _valid(d, ids, allowed)
    ][:MAX_SCENARIOS]
    if len(good) < 2:
        return templates, ["LLM scenarios failed validation; template scenarios used."]
    return good, []
