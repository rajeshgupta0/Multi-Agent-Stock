"""Validation of agent outputs by the Supervisor (Module 7).

The Supervisor checks that an output is structurally sound and carries the content the rest of
the workflow relies on. It does NOT re-check the agent's numbers or redo its analysis (rule 14).

Steps, in order:
1. None or {}                         -> empty_output
2. not a dict / BaseModel             -> invalid_output
3. Pydantic model_validate against the agent's output schema -> invalid_output with field errors
4. status 'failed' reported by the agent itself              -> invalid_output (not valid)
5. no metrics and no findings                                -> empty_output
6. per-agent required content (below)                        -> invalid_output
7. status 'partial'                                          -> valid, with a warning

Required content:
- fundamental: at least one metric with status 'ok', OR every non-ok metric is explained
  (a reason on the metric or a data_gaps entry for it).
- technical: SMA, EMA, RSI and MACD entries exist, each 'ok' or 'insufficient_data' with a
  reason; trend present (or its trend_slope metric explains why not).
- news: an articles list; it may be empty ONLY if data_gaps (or news_reason) explains why;
  every article has source_name, url and published_at.
- risk: historical_volatility and maximum_drawdown present (a value, or available=False with a
  reason); exactly 3 scenarios.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from app.agents.common.schemas import AgentOutputBase, MetricValue
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.schemas import RiskOutput
from app.agents.technical.schemas import TechnicalOutput

ValidationKind = Literal["ok", "empty_output", "invalid_output"]

OUTPUT_MODELS: dict[str, type[AgentOutputBase]] = {
    "fundamental": FundamentalOutput,
    "technical": TechnicalOutput,
    "news": NewsSentimentOutput,
    "risk": RiskOutput,
}
TECHNICAL_FAMILIES = ("sma_", "ema_", "rsi_", "macd")
MAX_ISSUES = 10


@dataclass
class ValidationResult:
    valid: bool
    model: AgentOutputBase | None
    issues: list[str] = field(default_factory=list)
    kind: ValidationKind = "ok"
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """JSON-safe form for ResearchState.validation."""
        return {
            "valid": self.valid,
            "kind": self.kind,
            "issues": self.issues,
            "warnings": self.warnings,
        }


def _invalid(issues: list[str], model: AgentOutputBase | None = None) -> ValidationResult:
    return ValidationResult(False, model, issues[:MAX_ISSUES], "invalid_output")


def _explained(m: MetricValue, gap_fields: set[str]) -> bool:
    return bool(m.reason) or m.name in gap_fields


# ------------------------------------------------------------------ per-agent content


def _check_fundamental(o: FundamentalOutput) -> list[str]:
    if any(m.status == "ok" for m in o.metrics):
        return []
    gaps = {g.field for g in o.data_gaps}
    unexplained = [m.name for m in o.metrics if not _explained(m, gaps)]
    if not o.metrics and not o.data_gaps:
        return ["no metric with status 'ok' and no data gaps explaining why"]
    return [f"metric {n} is not 'ok' and is not explained" for n in unexplained]


def _check_technical(o: TechnicalOutput) -> list[str]:
    issues: list[str] = []
    for family in TECHNICAL_FAMILIES:
        found = [m for m in o.metrics if m.name.startswith(family)]
        if not found:
            issues.append(f"no {family.rstrip('_').upper()} entries")
        for m in found:
            if m.status == "ok":
                if m.value is None:
                    issues.append(f"{m.name} is 'ok' without a value")
            elif m.status == "insufficient_data":
                if not m.reason:
                    issues.append(f"{m.name} is insufficient_data without a reason")
            else:
                issues.append(f"{m.name} has status {m.status!r}")
    if o.trend is None:
        slope = o.metric("trend_slope")
        if slope is None or not slope.reason:
            issues.append("trend missing and not explained")
    return issues


def _check_news(o: NewsSentimentOutput) -> list[str]:
    issues: list[str] = []
    if not o.articles and not o.data_gaps and not o.news_reason:
        issues.append("no articles and no data gap explaining why")
    for a in o.articles:
        missing = [
            name
            for name, value in (
                ("source_name", a.source_name),
                ("url", a.url),
                ("published_at", a.published_at),
            )
            if not value
        ]
        if missing:
            issues.append(f"article {a.id} missing {', '.join(missing)}")
    return issues


def _check_risk(o: RiskOutput) -> list[str]:
    issues: list[str] = []
    hv, md = o.historical_volatility, o.maximum_drawdown
    for name, section, value in (
        ("historical_volatility", hv, hv.annualised_hv if hv else None),
        ("maximum_drawdown", md, md.max_drawdown_pct if md else None),
    ):
        if section is None:
            issues.append(f"{name} missing")
        elif value is None and not (not section.available and section.reason):
            issues.append(f"{name} has no value and no reason")
    if len(o.scenarios) != 3:
        issues.append(f"expected 3 scenarios, got {len(o.scenarios)}")
    return issues


CHECKS = {
    "fundamental": _check_fundamental,
    "technical": _check_technical,
    "news": _check_news,
    "risk": _check_risk,
}


# ------------------------------------------------------------------ entry point


def validate_agent_output(agent: str, raw: Any) -> ValidationResult:
    """Validate one agent's raw output (model or dict). Never raises."""
    model_cls = OUTPUT_MODELS.get(agent)
    if model_cls is None:
        return _invalid([f"unknown agent {agent!r}"])
    if raw is None or (isinstance(raw, dict) and not raw):
        return ValidationResult(False, None, ["agent returned no output"], "empty_output")
    if isinstance(raw, BaseModel):
        raw = raw.model_dump(mode="json")
    if not isinstance(raw, dict):
        return _invalid([f"output is {type(raw).__name__}, expected an object"])
    try:
        model = model_cls.model_validate(raw)
    except ValidationError as exc:
        issues = [
            f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}" for e in exc.errors()
        ]
        return _invalid(issues)

    if model.status == "failed":
        return _invalid([f"agent reported failure: {model.error or 'no reason given'}"], model)
    if not model.metrics and not model.findings and not (agent == "news" and model.data_gaps):
        return ValidationResult(
            False, model, ["agent completed with no metrics and no findings"], "empty_output"
        )
    issues = CHECKS[agent](model)  # type: ignore[operator]
    if issues:
        return _invalid(issues, model)
    warnings = []
    if model.status == "partial":
        gaps = ", ".join(g.field for g in model.data_gaps[:5])
        warnings.append(
            f"{agent} output is partial" + (f" (data gaps: {gaps})" if gaps else "") + "."
        )
    return ValidationResult(True, model, [], "ok", warnings)
