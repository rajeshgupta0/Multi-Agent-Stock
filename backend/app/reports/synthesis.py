"""Deterministic merge of the validated agent outputs into themes (no LLM, no new numbers).

Input is always a ConsolidatedResearch. Findings with the same normalised title within a theme
are folded into one, keeping every evidence link.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common.schemas import AgentOutputBase, Confidence, Direction, Finding
from app.agents.risk.schemas import RiskFlag, RiskOutput
from app.supervisor.consolidate import ConsolidatedResearch
from app.supervisor.progress import AGENT_STAGE
from app.supervisor.state import ALL_AGENTS, AgentName

Theme = Literal["financial_health", "price_trend_momentum", "news_events", "risk"]
THEME_LABEL: dict[Theme, str] = {
    "financial_health": "Financial Health",
    "price_trend_momentum": "Price Trend & Momentum",
    "news_events": "News & Events",
    "risk": "Risk",
}
AGENT_THEME: dict[AgentName, Theme] = {
    "fundamental": "financial_health",
    "technical": "price_trend_momentum",
    "news": "news_events",
    "risk": "risk",
}
SEVERITY_CONFIDENCE: dict[str, Confidence] = {"high": "high", "medium": "medium", "low": "low"}
_WS = re.compile(r"[^a-z0-9]+")


class EvidenceLink(BaseModel):
    """One piece of evidence: a metric of an agent (with its stored value) or a source URL."""

    agent: str  # agent_name as in the stored outputs
    ref: str  # metric name or URL, exactly as the agent reported it
    kind: Literal["metric", "url", "text"]
    value: float | None = None  # the stored MetricValue.value, for metric refs
    unit: str | None = None


class ThemedFinding(BaseModel):
    id: str  # "<agent>:<finding id>" of the first occurrence
    theme: Theme
    title: str
    detail: str
    direction: Direction
    confidence: Confidence
    agents: list[str]
    merged_ids: list[str] = Field(default_factory=list)  # every source finding folded in
    evidence: list[EvidenceLink] = Field(default_factory=list)


class ThemeGroup(BaseModel):
    theme: Theme
    label: str
    findings: list[ThemedFinding] = Field(default_factory=list)
    available: bool = True
    reason: str | None = None  # why a theme is empty / not covered


class AgentCoverage(BaseModel):
    agent: str
    requested: bool
    status: Literal["completed", "partial", "unavailable", "skipped"]
    error: str | None = None
    duration_ms: int | None = None


class Coverage(BaseModel):
    agents: list[AgentCoverage]
    succeeded: list[str]
    failed: list[str]
    ratio: float  # succeeded / requested, 0..1


def dedupe_key(title: str) -> str:
    """Findings with the same normalised title are the same statement."""
    return _WS.sub(" ", title.lower()).strip()


def coverage(doc: ConsolidatedResearch) -> Coverage:
    outputs = doc.outputs()
    rows: list[AgentCoverage] = []
    for agent in ALL_AGENTS:
        out = outputs.get(agent)
        requested = doc.agent_status.get(agent) != "skipped"
        rows.append(
            AgentCoverage(
                agent=AGENT_STAGE[agent],
                requested=requested,
                status=("partial" if out.status == "partial" else "completed")
                if out
                else ("unavailable" if requested else "skipped"),
                error=None if out else doc.unavailable_reason(agent),
                duration_ms=out.duration_ms if out else None,
            )
        )
    wanted = [r for r in rows if r.requested]
    succeeded = [r.agent for r in wanted if r.status in ("completed", "partial")]
    return Coverage(
        agents=rows,
        succeeded=succeeded,
        failed=[r.agent for r in wanted if r.agent not in succeeded],
        ratio=round(len(succeeded) / len(wanted), 4) if wanted else 0.0,
    )


def _evidence(agent: str, out: AgentOutputBase, refs: Iterable[str]) -> list[EvidenceLink]:
    links: list[EvidenceLink] = []
    for ref in refs:
        m = out.metric(ref)
        if m is not None:
            links.append(
                EvidenceLink(agent=agent, ref=ref, kind="metric", value=m.value, unit=m.unit)
            )
        elif ref.startswith(("http://", "https://")):
            links.append(EvidenceLink(agent=agent, ref=ref, kind="url"))
        else:
            links.append(EvidenceLink(agent=agent, ref=ref, kind="text"))
    return links


def _from_finding(agent: AgentName, out: AgentOutputBase, f: Finding) -> ThemedFinding:
    name = AGENT_STAGE[agent]
    return ThemedFinding(
        id=f"{name}:{f.id}",
        theme=AGENT_THEME[agent],
        title=f.title,
        detail=f.detail,
        direction=f.direction,
        confidence=f.confidence,
        agents=[name],
        merged_ids=[f"{name}:{f.id}"],
        evidence=_evidence(name, out, f.evidence),
    )


def _from_flag(out: RiskOutput, flag: RiskFlag) -> ThemedFinding:
    return ThemedFinding(
        id=f"risk:flag:{flag.id}",
        theme="risk",
        title=flag.title,
        detail=flag.detail,
        direction="negative" if not flag.general else "neutral",
        confidence="medium" if flag.general else SEVERITY_CONFIDENCE[flag.severity],
        agents=["risk"],
        merged_ids=[f"risk:flag:{flag.id}"],
        evidence=_evidence("risk", out, flag.evidence),
    )


def _fold(existing: ThemedFinding, item: ThemedFinding) -> None:
    existing.agents += [a for a in item.agents if a not in existing.agents]
    existing.merged_ids += [i for i in item.merged_ids if i not in existing.merged_ids]
    seen = {(e.agent, e.ref) for e in existing.evidence}
    existing.evidence += [e for e in item.evidence if (e.agent, e.ref) not in seen]
    if existing.direction != item.direction:
        existing.direction = "mixed"


def merge_findings(doc: ConsolidatedResearch) -> list[ThemeGroup]:
    outputs = doc.outputs()
    groups: list[ThemeGroup] = []
    for agent in ALL_AGENTS:
        theme = AGENT_THEME[agent]
        out = outputs.get(agent)
        if out is None:
            groups.append(
                ThemeGroup(
                    theme=theme,
                    label=THEME_LABEL[theme],
                    available=False,
                    reason=doc.unavailable_reason(agent),
                )
            )
            continue
        items = [_from_finding(agent, out, f) for f in out.findings]
        if isinstance(out, RiskOutput):
            items += [_from_flag(out, flag) for flag in out.risk_flags]
        bucket: dict[str, ThemedFinding] = {}
        for item in items:
            first = bucket.setdefault(dedupe_key(item.title), item)
            if first is not item:
                _fold(first, item)
        groups.append(
            ThemeGroup(
                theme=theme,
                label=THEME_LABEL[theme],
                findings=list(bucket.values()),
                reason=None if bucket else "no findings were produced for this theme",
            )
        )
    return groups
