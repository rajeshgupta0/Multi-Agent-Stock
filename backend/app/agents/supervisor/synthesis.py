"""Deterministic merge of agent outputs (no LLM, no new numbers)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.agents.common.schemas import AgentOutputBase, Finding
from app.agents.risk.schemas import RiskFlag, RiskOutput

from .schemas import (
    AGENT_THEME,
    SOURCE_AGENTS,
    THEME_LABEL,
    THEMES,
    AgentCoverage,
    AgentRunStatus,
    Coverage,
    EvidenceLink,
    SourceAgent,
    SupervisorInput,
    ThemedFinding,
    ThemeGroup,
)

SEVERITY_CONFIDENCE = {"high": "high", "medium": "medium", "low": "low"}
_WS = re.compile(r"[^a-z0-9]+")


def dedupe_key(title: str) -> str:
    """Findings with the same normalised title are the same statement."""
    return _WS.sub(" ", title.lower()).strip()


def outputs(x: SupervisorInput) -> dict[SourceAgent, AgentOutputBase | None]:
    return {
        "fundamental": x.fundamental,
        "technical": x.technical,
        "news_sentiment": x.news,
        "risk": x.risk,
    }


def agent_status(x: SupervisorInput, agent: SourceAgent) -> AgentRunStatus:
    out = outputs(x)[agent]
    if agent not in x.requested_agents:
        return "skipped"
    if out is None:
        err = x.agent_errors.get(agent, "")
        return "timeout" if "timed out" in err.lower() else ("failed" if err else "missing")
    return out.status


def coverage(x: SupervisorInput) -> Coverage:
    rows: list[AgentCoverage] = []
    for agent in SOURCE_AGENTS:
        out = outputs(x)[agent]
        status = agent_status(x, agent)
        rows.append(
            AgentCoverage(
                agent=agent,
                requested=agent in x.requested_agents,
                status=status,
                error=x.agent_errors.get(agent) or (out.error if out else None),
                duration_ms=out.duration_ms if out else None,
            )
        )
    succeeded = [r.agent for r in rows if r.requested and r.status in ("completed", "partial")]
    failed = [r.agent for r in rows if r.requested and r.status not in ("completed", "partial")]
    requested = len([r for r in rows if r.requested])
    return Coverage(
        agents=rows,
        succeeded=succeeded,
        failed=failed,
        ratio=round(len(succeeded) / requested, 4) if requested else 0.0,
    )


def _evidence(agent: SourceAgent, out: AgentOutputBase, refs: Iterable[str]) -> list[EvidenceLink]:
    links: list[EvidenceLink] = []
    for ref in refs:
        metric = out.metric(ref)
        if metric is not None:
            links.append(
                EvidenceLink(
                    agent=agent, ref=ref, kind="metric", value=metric.value, unit=metric.unit
                )
            )
        elif ref.startswith(("http://", "https://")):
            links.append(EvidenceLink(agent=agent, ref=ref, kind="url"))
        else:
            links.append(EvidenceLink(agent=agent, ref=ref, kind="text"))
    return links


def _from_finding(agent: SourceAgent, out: AgentOutputBase, f: Finding) -> ThemedFinding:
    return ThemedFinding(
        id=f"{agent}:{f.id}",
        theme=AGENT_THEME[agent],
        title=f.title,
        detail=f.detail,
        direction=f.direction,
        confidence=f.confidence,
        agents=[agent],
        merged_ids=[f"{agent}:{f.id}"],
        evidence=_evidence(agent, out, f.evidence),
    )


def _from_flag(out: RiskOutput, flag: RiskFlag) -> ThemedFinding:
    return ThemedFinding(
        id=f"risk:flag:{flag.id}",
        theme="risk",
        title=flag.title,
        detail=flag.detail,
        direction="negative" if not flag.general else "neutral",
        confidence="medium" if flag.general else SEVERITY_CONFIDENCE[flag.severity],  # type: ignore[arg-type]
        agents=["risk"],
        merged_ids=[f"risk:flag:{flag.id}"],
        evidence=_evidence("risk", out, flag.evidence),
    )


def merge_findings(x: SupervisorInput) -> list[ThemeGroup]:
    """Group by theme; fold duplicates (same normalised title) into one, keeping all evidence."""
    by_theme: dict[str, dict[str, ThemedFinding]] = {t: {} for t in THEMES}
    for agent, out in outputs(x).items():
        if out is None or out.status == "failed":
            continue
        items = [_from_finding(agent, out, f) for f in out.findings]
        if isinstance(out, RiskOutput):
            items += [_from_flag(out, flag) for flag in out.risk_flags]
        for item in items:
            bucket = by_theme[item.theme]
            key = dedupe_key(item.title)
            existing = bucket.get(key)
            if existing is None:
                bucket[key] = item
                continue
            for a in item.agents:
                if a not in existing.agents:
                    existing.agents.append(a)
            existing.merged_ids.extend(i for i in item.merged_ids if i not in existing.merged_ids)
            seen = {(e.agent, e.ref) for e in existing.evidence}
            existing.evidence.extend(e for e in item.evidence if (e.agent, e.ref) not in seen)
            if existing.direction != item.direction:
                existing.direction = "mixed"
    status = {a: agent_status(x, a) for a in SOURCE_AGENTS}
    groups: list[ThemeGroup] = []
    for theme in THEMES:
        agent = next(a for a, t in AGENT_THEME.items() if t == theme)
        findings = list(by_theme[theme].values())
        ok = status[agent] in ("completed", "partial")
        reason = None
        if not ok:
            reason = f"{agent.replace('_', ' ')} agent {status[agent]}" + (
                f": {x.agent_errors[agent]}" if agent in x.agent_errors else ""
            )
        elif not findings:
            reason = "no findings were produced for this theme"
        groups.append(
            ThemeGroup(
                theme=theme,
                label=THEME_LABEL[theme],
                findings=findings,
                available=ok,
                reason=reason,
            )
        )
    return groups


def allowed_numbers(x: SupervisorInput, groups: list[ThemeGroup]) -> list[float | None]:
    """Numbers the executive summary may use: the stored metric values of every agent output
    plus the numbers already written into the merged findings."""
    from app.llm.guardrails import extract_numbers

    nums: list[float | None] = []
    for out in outputs(x).values():
        if out is not None:
            nums += [m.value for m in out.metrics]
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
