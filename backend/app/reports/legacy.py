"""Tasks finished before Module 7 have no ConsolidatedResearch. Build one from what they stored,
so their reports still open. Nothing is recomputed except the conflict comparison."""

from __future__ import annotations

from typing import Any

from app.models.user_data import ResearchTask
from app.supervisor.conflicts import detect_conflicts
from app.supervisor.consolidate import (
    NOT_REQUESTED,
    ConsolidatedResearch,
    UnavailableSection,
    collect_provenance,
    overall_status,
)
from app.supervisor.progress import AGENT_STAGE
from app.supervisor.state import ALL_AGENTS


def is_consolidated(stored: dict[str, Any] | None) -> bool:
    return bool(stored) and "overall_status" in (stored or {})


def consolidated_from_legacy(task: ResearchTask) -> ConsolidatedResearch:
    outputs = task.agent_outputs or {}
    old = {
        a["agent"]: a.get("error")
        for a in ((task.supervisor_output or {}).get("coverage") or {}).get("agents", [])
    }
    results: dict[str, Any] = {}
    status: dict[str, str] = {}
    for agent in ALL_AGENTS:
        raw = outputs.get(AGENT_STAGE[agent])
        ok = raw is not None and raw.get("status") != "failed"
        results[agent] = raw if ok else None
        skipped = agent not in task.requested_agents
        status[agent] = "completed" if ok else ("skipped" if skipped else "unavailable")
    doc = ConsolidatedResearch(
        task_id=str(task.task_id),
        company=task.security.name,
        ticker=task.security.symbol,
        market=task.security.exchange,
        currency=task.security.currency,
        analysis_period=task.analysis_period,
        generated_at=task.completed_at or task.created_at,
        overall_status=overall_status(status),
        agent_status=status,  # type: ignore[arg-type]
        **results,
        unavailable_sections=[
            UnavailableSection(
                agent=a,
                reason=NOT_REQUESTED
                if status[a] == "skipped"
                else old.get(AGENT_STAGE[a]) or "the agent failed",
            )
            for a in ALL_AGENTS
            if results[a] is None
        ],
        data_snapshot=task.data_snapshot_ids or {},
    )
    doc.conflicts = detect_conflicts(doc.fundamental, doc.technical, doc.news, doc.risk)
    doc.provenance = collect_provenance(doc.outputs())
    return doc
