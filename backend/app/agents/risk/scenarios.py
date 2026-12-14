"""Alternative scenarios (Module 6, G): exactly three, Positive / Negative / Uncertain.

Drivers are chosen deterministically from evidence already in the Risk output (financial-risk
statuses, trend, news sentiment, supported sector risks, drawdown level, conflicts, missing
information). Each driver cites the item it comes from. The LLM only turns a scenario's drivers
into 2-3 plain sentences; its text is rejected (and the template used instead) when it adds a
number not in the drivers' evidence, or uses probability, forecast ("will"), target or advice
language. Every scenario carries the label "Hypothetical scenario, not a forecast."
"""

from __future__ import annotations

import json
import re

import structlog
from pydantic import BaseModel

from app.agents.risk.qualitative import Signals
from app.agents.risk.schemas import (
    ConflictingFinding,
    FinancialRisk,
    InformationIssue,
    MaximumDrawdown,
    RiskConfig,
    Scenario,
    ScenarioDriver,
    SectorRiskAssessment,
)
from app.llm.client import LLMClient, LLMError
from app.llm.guardrails import assert_no_new_numbers, extract_numbers
from app.llm.prompts import load_prompt

logger = structlog.get_logger(__name__)

KINDS = ("positive", "negative", "uncertain")
TITLES = {
    "positive": "Positive scenario",
    "negative": "Negative scenario",
    "uncertain": "Uncertain scenario",
}
MAX_DRIVERS = 4
BANNED = re.compile(
    r"(%|\bprobab\w*|\bchance\b|\blikel\w*|\bodds\b|\bforecast\w*|\bpredict\w*|\bwill\b"
    r"|\bexpect\w*|\bprice target\b|\btarget price\b|\btarget\b|\bbuy\b|\bsell\b|\bhold\b"
    r"|\brecommend\w*|\bshould invest\w*)",
    re.IGNORECASE,
)
NO_EVIDENCE = ScenarioDriver(
    text="no company-specific evidence in the data points this way",
    source_id="no_evidence",
    evidence="none of the computed findings supports this direction",
)

POSITIVE_TEXT = {
    "increasing_debt": "debt does not keep rising",
    "declining_revenue_profitability": "revenue and margins hold up",
    "reduced_cash_flow": "operating cash flow stays healthy",
    "weak_financial_stability": "the balance sheet stays stable",
    "increasing_operating_expenses": "costs stay in line with revenue",
}
NEGATIVE_TEXT = {
    "increasing_debt": "debt keeps rising",
    "declining_revenue_profitability": "revenue or margins keep falling",
    "reduced_cash_flow": "cash flow keeps weakening",
    "weak_financial_stability": "financial stability weakens further",
    "increasing_operating_expenses": "costs keep growing faster than revenue",
}


def build_drivers(
    *,
    financial: list[FinancialRisk],
    signals: Signals,
    sector: SectorRiskAssessment | None,
    drawdown: MaximumDrawdown | None,
    volatility_label: str | None,
    conflicts: list[ConflictingFinding],
    issues: list[InformationIssue],
    cfg: RiskConfig,
) -> dict[str, list[ScenarioDriver]]:
    pos: list[ScenarioDriver] = []
    neg: list[ScenarioDriver] = []
    unc: list[ScenarioDriver] = []
    for r in financial:
        if r.status == "not_identified" and r.id in POSITIVE_TEXT:
            pos.append(ScenarioDriver(text=POSITIVE_TEXT[r.id], source_id=r.id, evidence=r.reason))
        elif r.status == "identified" and r.id in NEGATIVE_TEXT:
            neg.append(ScenarioDriver(text=NEGATIVE_TEXT[r.id], source_id=r.id, evidence=r.reason))
        elif r.status == "cannot_confirm":
            unc.append(
                ScenarioDriver(
                    text=f"{r.name.lower()} cannot be confirmed with the data available",
                    source_id=r.id,
                    evidence=r.reason,
                )
            )
    if signals.trend == "upward":
        pos.append(
            ScenarioDriver(
                text="the upward price trend continues",
                source_id="technical_trend",
                evidence="Technical trend classified as upward.",
            )
        )
    elif signals.trend == "downward":
        neg.append(
            ScenarioDriver(
                text="the downward price trend continues",
                source_id="technical_trend",
                evidence="Technical trend classified as downward.",
            )
        )
    score = signals.news_score
    if score is not None and score > cfg.news_positive_threshold:
        pos.append(
            ScenarioDriver(
                text="news coverage stays positive",
                source_id="news_sentiment",
                evidence=f"Recency-weighted news sentiment {score:.2f}.",
            )
        )
    elif score is not None and score < cfg.news_negative_threshold:
        neg.append(
            ScenarioDriver(
                text="news coverage stays negative",
                source_id="news_sentiment",
                evidence=f"Recency-weighted news sentiment {score:.2f}.",
            )
        )
    if sector is not None:
        for s in sector.items:
            if s.status == "supported_by_news":
                neg.append(
                    ScenarioDriver(
                        text=f"{s.category} pressures reported in the news grow",
                        source_id=s.id,
                        evidence=f"{s.theme} Article: {s.articles[0].title}"
                        if s.articles
                        else s.theme,
                    )
                )
    if drawdown is not None and drawdown.downside_risk_level == "high":
        neg.append(
            ScenarioDriver(
                text="prices stay far below their earlier peak",
                source_id="maximum_drawdown",
                evidence=f"Maximum drawdown {drawdown.max_drawdown_pct:.2f}% ({drawdown.recovery_status}).",
            )
        )
    if volatility_label == "relatively low":
        pos.append(
            ScenarioDriver(
                text="price swings stay relatively small",
                source_id="historical_volatility",
                evidence="Volatility labelled relatively low.",
            )
        )
    elif volatility_label == "relatively high":
        unc.append(
            ScenarioDriver(
                text="large price swings continue in both directions",
                source_id="historical_volatility",
                evidence="Volatility labelled relatively high.",
            )
        )
    for c in conflicts:
        unc.append(
            ScenarioDriver(
                text=f"signals keep pointing in different directions ({c.topic.lower()})",
                source_id=c.id,
                evidence=f"{c.finding_a.statement} {c.finding_b.statement}",
            )
        )
    for i in issues:
        if i.kind in ("unverifiable", "unavailable"):
            unc.append(
                ScenarioDriver(
                    text=f"{i.title.lower()} stays unresolved", source_id=i.id, evidence=i.detail
                )
            )
    return {
        "positive": pos[:MAX_DRIVERS] or [NO_EVIDENCE],
        "negative": neg[:MAX_DRIVERS] or [NO_EVIDENCE],
        "uncertain": unc[:MAX_DRIVERS] or [NO_EVIDENCE],
    }


def _join(texts: list[str]) -> str:
    return texts[0] if len(texts) == 1 else ", ".join(texts[:-1]) + " and " + texts[-1]


def template_text(kind: str, drivers: list[ScenarioDriver]) -> str:
    if drivers == [NO_EVIDENCE]:
        return (
            f"No company-specific evidence in the data available points to a {kind} scenario. "
            "This does not rule one out; it only means none of the computed findings supports it."
        )
    what = _join([d.text for d in drivers])
    tail = {
        "positive": "the company's position would look stronger than in the data today.",
        "negative": "pressure on the company's finances or share price would increase.",
        "uncertain": "the overall picture would stay mixed and difficult to interpret.",
    }[kind]
    return f"Suppose {what}. In that case {tail} This is one possible path built from the findings listed, not a forecast."


def template_scenarios(drivers: dict[str, list[ScenarioDriver]]) -> list[Scenario]:
    return [
        Scenario(
            title=TITLES[k],
            kind=k,  # type: ignore[arg-type]
            description=template_text(k, drivers[k]),
            drivers=drivers[k],
            based_on=[d.source_id for d in drivers[k] if d.source_id != "no_evidence"],
        )
        for k in KINDS
    ]


class ScenarioTexts(BaseModel):
    positive: str
    negative: str
    uncertain: str


def valid_text(text: str, drivers: list[ScenarioDriver]) -> bool:
    if not text.strip() or BANNED.search(text):
        return False
    sentences = [s for s in re.split(r"[.!?]+\s", text.strip()) if s.strip()]
    if not 1 <= len(sentences) <= 4:
        return False
    allowed = [v for d in drivers for _raw, v in extract_numbers(f"{d.text} {d.evidence}")]
    return assert_no_new_numbers(text, allowed).ok


async def generate_scenarios(
    llm: LLMClient | None, company: str, drivers: dict[str, list[ScenarioDriver]]
) -> tuple[list[Scenario], list[str]]:
    scenarios = template_scenarios(drivers)
    if llm is None:
        return scenarios, []
    payload = {k: [{"driver": d.text, "evidence": d.evidence} for d in drivers[k]] for k in KINDS}
    user = (
        f"For {company}, write each of the three hypothetical scenarios below in 2-3 plain "
        "sentences, using ONLY its drivers. Describe what would be different if the drivers held. "
        "Do not use numbers that are not in the evidence, percentages, probabilities, the word "
        "'will', forecasts, price targets, or buy/sell/hold language.\nScenarios:\n"
        + json.dumps(payload, ensure_ascii=False)
    )
    try:
        result = await llm.complete_structured(load_prompt("risk"), user, ScenarioTexts)
    except LLMError as exc:
        logger.warning("risk_scenarios_llm_failed", error=str(exc)[:200])
        return scenarios, [f"LLM scenarios unavailable ({type(exc).__name__}); templates used."]
    warnings: list[str] = []
    for s in scenarios:
        text = getattr(result.value, str(s.kind)).strip()
        if valid_text(text, s.drivers):
            s.description, s.method = text, "llm"
        else:
            warnings.append(f"LLM {s.kind} scenario failed validation; template used.")
    return scenarios, warnings
