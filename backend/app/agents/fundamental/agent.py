"""Fundamental Analysis agent."""

from __future__ import annotations

import json
from typing import ClassVar

from app.agents.common.base import BaseAgent
from app.agents.common.schemas import MetricValue
from app.agents.fundamental.analysis import (
    FINDING_THRESHOLDS,
    build_findings,
    build_history,
    data_gaps,
    peer_comparison,
    statement_warnings,
    template_summary,
)
from app.agents.fundamental.calculations import compute_all, statement_currency
from app.agents.fundamental.schemas import CurrencyCheck, FundamentalInput, FundamentalOutput
from app.agents.registry import register_agent
from app.llm.client import LLMClient
from app.llm.guardrails import narrate
from app.llm.prompts import load_prompt


def _allowed_numbers(output: FundamentalOutput) -> list[float | None]:
    nums: list[float | None] = []
    for m in output.metrics:
        nums.append(m.value)
        nums.extend(v for v in m.inputs.values() if isinstance(v, int | float))
    for row in output.history:
        nums.extend(p.value for p in row.values)
        nums.append(row.change_pct)
        nums.extend(float(p.period_end.year) for p in row.values)
    if output.peer_comparison:
        nums.extend(output.peer_comparison.peer_median.values())
        nums.extend(float(c) for c in output.peer_comparison.peers_with_data.values())
    nums.extend(float(v) for v in FINDING_THRESHOLDS.values())
    nums.extend([2.0, 1.0, 100.0])  # direction band, ratios "1x", percent base
    return nums


def _llm_payload(output: FundamentalOutput) -> str:
    def m(x: MetricValue) -> dict[str, object]:
        return {
            "name": x.name,
            "value": x.value,
            "unit": x.unit,
            "period": x.period,
            "status": x.status,
            "reason": x.reason,
        }

    return json.dumps(
        {
            "company": output.security.model_dump(mode="json"),
            "metrics": [m(x) for x in output.metrics],
            "history_direction": {r.metric: r.direction for r in output.history},
            "findings": [f.title for f in output.findings],
            "peer_comparison": (
                {
                    "company": output.peer_comparison.company,
                    "peer_median": output.peer_comparison.peer_median,
                    "note": output.peer_comparison.note,
                }
                if output.peer_comparison
                else None
            ),
            "currency_note": output.currency_check.note if output.currency_check else None,
        },
        default=str,
    )


@register_agent
class FundamentalAgent(BaseAgent[FundamentalInput, FundamentalOutput]):
    name = "fundamental"
    version = "1.0.0"
    description = (
        "Growth, profitability, valuation, leverage, liquidity and cash-flow ratios from reported "
        "financial statements, with history, peer comparison and data-quality checks."
    )
    input_model = FundamentalInput
    output_model = FundamentalOutput
    llm: LLMClient | None

    STATEMENTS_FOR_COMPLETE: ClassVar[tuple[str, ...]] = (
        "income_annual",
        "balance_annual",
        "cashflow_annual",
    )

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm

    async def _run(self, agent_input: FundamentalInput) -> FundamentalOutput:
        metrics = compute_all(agent_input, agent_input.fx)
        history = build_history(agent_input)
        peers = peer_comparison(agent_input, metrics)
        findings = build_findings(metrics, history, peers)

        stmt_ccy = statement_currency(agent_input)
        price_ccy = agent_input.latest_price.currency.upper()
        consistent = stmt_ccy == price_ccy
        fx_applied = agent_input.fx if (not consistent and agent_input.fx) else None
        note = None
        if not consistent:
            note = (
                f"Price is in {price_ccy} and statements are in {stmt_ccy or 'an unknown currency'}. "
                + (
                    f"Per-share statement values were converted at {fx_applied.rate:.4f} "
                    f"({fx_applied.source}, {fx_applied.as_of.isoformat()})."
                    if fx_applied
                    else "Price-based ratios (P/E, P/B) are not computed without a documented FX conversion."
                )
            )

        warnings = statement_warnings(agent_input)
        complete = all(
            getattr(agent_input, a).available and getattr(agent_input, a).periods
            for a in self.STATEMENTS_FOR_COMPLETE
        )
        output = FundamentalOutput(
            agent_name=self.name,
            agent_version=self.version,
            security=agent_input.security,
            analysis_period=agent_input.analysis_period,
            inputs_summary={
                "annual_periods": len(agent_input.income_annual.periods),
                "quarterly_periods": len(agent_input.income_quarterly.periods),
                "statement_currency": stmt_ccy,
                "price_currency": price_ccy,
                "latest_price_date": (
                    agent_input.latest_price.date.isoformat()
                    if agent_input.latest_price.date
                    else None
                ),
                "peers_requested": len(agent_input.peers),
            },
            metrics=metrics,
            findings=findings,
            data_gaps=data_gaps(agent_input, metrics),
            warnings=warnings,
            provenance=agent_input.provenance,
            status="completed" if complete else "partial",
            history=history,
            peer_comparison=peers,
            currency_check=CurrencyCheck(
                price_currency=price_ccy,
                statement_currency=stmt_ccy,
                consistent=consistent,
                fx_applied=fx_applied,
                note=note,
            ),
        )
        company = (
            agent_input.profile.name
            if agent_input.profile and agent_input.profile.name
            else agent_input.security.symbol
        )
        template = template_summary(company, metrics, findings)
        narration = await narrate(
            self.llm,
            system=load_prompt("fundamental"),
            user=(
                "Explain these fundamental metrics in plain language (4-6 sentences). "
                "Mention data that is not available. Data:\n" + _llm_payload(output)
            ),
            allowed_numbers=_allowed_numbers(output),
            template_text=template,
        )
        output.summary_text = narration.text
        output.llm_used = narration.llm_used
        output.warnings.extend(narration.warnings)
        return output
