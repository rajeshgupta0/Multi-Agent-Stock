"""research_tasks.progress: the live view of a run, written by service.py and streamed by the
SSE endpoint. The stage names are part of the API contract, so News is `news_sentiment` here."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .errors import RETRY_ONCE
from .state import ALL_AGENTS, AgentName

STAGES: tuple[str, ...] = (
    "data",
    "fundamental",
    "technical",
    "news_sentiment",
    "risk",
    "synthesis",
    "report",
)
TERMINAL = frozenset({"completed", "partial", "failed"})
# Supervisor / requested_agents name -> agent_name used in stored outputs and stages
AGENT_STAGE: dict[AgentName, str] = {
    "fundamental": "fundamental",
    "technical": "technical",
    "news": "news_sentiment",
    "risk": "risk",
}
FINAL_STAGE = frozenset({"completed", "partial", "failed", "unavailable", "skipped"})


def initial_progress(requested: list[str]) -> dict[str, Any]:
    wanted = {stage for agent, stage in AGENT_STAGE.items() if agent in requested}
    stages: dict[str, dict[str, Any]] = {}
    for s in STAGES:
        skipped = s in AGENT_STAGE.values() and s not in wanted
        stages[s] = {
            "status": "skipped" if skipped else "pending",
            "started_at": None,
            "finished_at": None,
            "duration_ms": None,
            "detail": "not requested" if skipped else None,
        }
    return {
        "seq": 0,
        "stage": "queued",
        "step": None,  # the workflow node currently running
        "stages": stages,
        "agent_status": {
            a: "pending" if a in requested else "skipped" for a in AGENT_STAGE
        },
        "retry_count": {},
        "errors": {},
        "warnings": [],
        "updated_at": None,
    }  # fmt: skip


def set_stage(
    progress: dict[str, Any], stage: str, status: str, now: datetime, detail: str | None = None
) -> None:
    """Update one stage in place. The duration covers all attempts, including the waits."""
    st = progress["stages"][stage]
    if st["started_at"] is None and status == "running":
        st["started_at"] = now.astimezone(UTC).isoformat()
    st["status"], st["detail"] = status, detail
    if status == "unavailable" and st["finished_at"]:
        return  # the last attempt ended earlier; keep its time
    st["finished_at"] = st["duration_ms"] = None
    if status in FINAL_STAGE and st["started_at"]:
        st["finished_at"] = now.astimezone(UTC).isoformat()
        elapsed = now - datetime.fromisoformat(st["started_at"])
        st["duration_ms"] = max(0, int(elapsed.total_seconds() * 1000))
    if status == "running":
        progress["stage"] = stage


def skip_pending(progress: dict[str, Any], now: datetime, detail: str) -> None:
    """Close whatever did not finish. An agent that never started is 'skipped'; one that was
    interrupted is 'unavailable', so it can never look completed or still running."""
    for name, st in progress["stages"].items():
        if st["status"] not in FINAL_STAGE:
            interrupted = st["status"] in ("running", "retrying")
            set_stage(progress, name, "unavailable" if interrupted else "skipped", now, detail)
    for agent, status in progress["agent_status"].items():
        if status not in ("completed", "unavailable", "skipped"):
            progress["agent_status"][agent] = "skipped" if status == "pending" else "unavailable"


# Stage statuses that are not agent statuses, for tasks stored before Module 7.
_OLD_STATUS: dict[str, str] = {
    "partial": "completed",
    "timeout": "unavailable",
    "failed": "unavailable",
}


def agent_statuses(progress: dict[str, Any], requested: list[str]) -> dict[str, str]:
    """The Supervisor's status per agent (short names), also for older tasks."""
    known = progress.get("agent_status") or {}
    stages = progress.get("stages") or {}
    out: dict[str, str] = {}
    for agent in ALL_AGENTS:
        stage = (stages.get(AGENT_STAGE[agent]) or {}).get("status")
        fallback = "pending" if agent in requested else "skipped"
        out[agent] = known.get(agent) or _OLD_STATUS.get(str(stage), stage) or fallback
    return out


def _report_view(progress: dict[str, Any], status: str) -> dict[str, Any]:
    stage = (progress.get("stages") or {}).get("report")
    if stage is None:  # stored before Module 8: the report is made on first use
        return {"status": "pending" if status != "failed" else "skipped", "detail": None}
    return {"status": stage["status"], "detail": stage["detail"]}


def status_view(
    task_id: Any,
    status: str,
    progress: dict[str, Any],
    requested: list[str],
    error: str | None,
    max_retries: int,
) -> dict[str, Any]:
    """The public status object of a task: returned by /status and streamed by /events."""
    agents = []
    states = agent_statuses(progress, requested)
    for agent in ALL_AGENTS:
        stage = (progress.get("stages") or {}).get(AGENT_STAGE[agent]) or {}
        errors = (progress.get("errors") or {}).get(agent) or []
        last = errors[-1] if errors else {}
        retries = 1 if last.get("kind") in RETRY_ONCE else max_retries
        agents.append(
            {
                "name": agent,
                "status": states[agent],
                "retry_count": (progress.get("retry_count") or {}).get(agent, 0),
                "max_attempts": retries + 1,
                "last_error_kind": last.get("kind"),
                "last_error_message": last.get("message"),
                "started_at": stage.get("started_at"),
                "finished_at": stage.get("finished_at"),
                "duration_ms": stage.get("duration_ms"),
                "detail": stage.get("detail"),
            }
        )
    step = progress.get("step")
    if status in TERMINAL:
        step = None
    elif step is None:
        step = "queued" if status == "queued" else "collect_data"
    return {
        "task_id": task_id,
        "overall_status": status,
        "current_step": step,
        "agents": agents,
        "warnings": progress.get("warnings") or [],
        "report": _report_view(progress, status),
        "error": error,
        "updated_at": progress.get("updated_at"),
    }
