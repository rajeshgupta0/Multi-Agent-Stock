"""Runs one research task: data stage -> LangGraph workflow -> stored result and report.

The graph is consumed with `astream(stream_mode=["updates", "custom"])`. After every node
update the task's `progress` is saved, and the SSE endpoint sends each saved change. The custom
events add what an update cannot show: that an agent has STARTED or is about to be retried.

Database: every write uses its own short session, and only this module writes the task row, one
event at a time, so the parallel agents never share a session with it.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.common.runtime import RunnerDeps
from app.agents.news_sentiment.finbert import SentimentScorer
from app.agents.registry import get_agent_class
from app.core.config import get_settings
from app.llm.client import LLMClient
from app.models.security import Security
from app.models.user_data import AgentResult, ResearchTask
from app.providers.news.registry import NewsSources
from app.providers.registry import ProviderRegistry

from .consolidate import ConsolidatedResearch, analysis_error
from .data_stage import NO_DATA, collect_data
from .progress import AGENT_STAGE, TERMINAL, initial_progress, set_stage, skip_pending
from .registry import AgentRegistry, default_registry
from .state import SupervisorSettings
from .workflow import build_workflow, open_checkpointer, run_config

logger = structlog.get_logger("app.research")


@dataclass
class ResearchDeps:
    session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    registry: ProviderRegistry
    news_sources: NewsSources
    scorer: SentimentScorer | None
    llm_factory: Callable[[], LLMClient | None]
    agents_factory: Callable[[RunnerDeps, SupervisorSettings], AgentRegistry] = default_registry
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    settings: SupervisorSettings = field(default_factory=SupervisorSettings.from_settings)


@dataclass(frozen=True)
class _Task:
    task_id: uuid.UUID
    user_id: uuid.UUID
    period: str
    requested: list[str]
    security: Security


class _Recorder:
    """Applies stream events to the progress document and saves it."""

    def __init__(self, deps: ResearchDeps, task: _Task) -> None:
        self.deps, self.task = deps, task
        self.progress = initial_progress(task.requested)
        self.final: dict[str, Any] | None = None
        self.report: dict[str, Any] | None = None

    async def save(self, *runs: AgentResult, **columns: Any) -> None:
        self.progress["seq"] += 1
        self.progress["updated_at"] = datetime.now(UTC).isoformat()
        async with self.deps.session_factory() as db:
            db.add_all(runs)
            await db.execute(
                update(ResearchTask)
                .where(
                    ResearchTask.task_id == self.task.task_id,
                    ResearchTask.user_id == self.task.user_id,
                )
                .values(progress=self.progress, **columns)
            )
            await db.commit()

    async def stage(self, name: str, status: str, detail: str | None = None) -> None:
        set_stage(self.progress, name, status, datetime.now(UTC), detail)
        await self.save()

    async def on_event(self, e: dict[str, Any]) -> None:
        now = datetime.now(UTC)
        kind = e["event"]
        if kind == "step":
            self.progress["step"] = e["step"]
            if e["step"] == "identify_conflicts":
                set_stage(self.progress, "synthesis", "running", now)
            elif e["step"] == "generate_report":
                set_stage(self.progress, "report", "running", now)
            await self.save()
        elif kind == "agent_running":
            # A second or third attempt stays 'retrying' until it ends.
            again = e["attempt"] > 1
            status = "retrying" if again else "running"
            self.progress["agent_status"][e["agent"]] = status
            detail = f"attempt {e['attempt']}" if again else None
            set_stage(self.progress, AGENT_STAGE[e["agent"]], status, now, detail)
            await self.save()
        elif kind == "agent_retrying":
            self.progress["agent_status"][e["agent"]] = "retrying"
            self.progress["retry_count"][e["agent"]] = e["retry"]
            detail = f"retry {e['retry']} after: {e['reason']}"
            set_stage(self.progress, AGENT_STAGE[e["agent"]], "retrying", now, detail)
            await self.save()
        elif kind == "attempt_finished":
            await self.save(self._agent_run(e))

    def _agent_run(self, e: dict[str, Any]) -> AgentResult:
        name = AGENT_STAGE[e["agent"]]
        output = e["output"]
        return AgentResult(
            task_id=self.task.task_id,
            agent_name=name,
            agent_version=output["agent_version"] if output else get_agent_class(name).version,
            status=e["status"],
            started_at=e["started_at"],
            finished_at=e["finished_at"],
            duration_ms=int((e["finished_at"] - e["started_at"]).total_seconds() * 1000),
            error=e["error"],
            output=output,
        )

    async def on_update(self, node: str, changed: dict[str, Any]) -> None:
        """One finished node: `changed` holds only the state keys it returned."""
        now = datetime.now(UTC)
        p = self.progress
        p["retry_count"].update(changed.get("retry_count") or {})
        p["errors"].update(changed.get("errors") or {})
        p["warnings"] += changed.get("warnings") or []
        for agent, status in (changed.get("agent_status") or {}).items():
            p["agent_status"][agent] = status
            if status in ("pending", "skipped"):
                continue
            shown, detail = status, None
            if status == "completed":
                output = changed.get(f"{agent}_result") or {}
                shown = output.get("status", "completed")
                if shown == "partial":
                    detail = "; ".join(
                        f"{g['field']}: {g['reason']}" for g in output["data_gaps"][:3]
                    )
            elif p["errors"].get(agent):
                detail = p["errors"][agent][-1]["message"]
            set_stage(p, AGENT_STAGE[agent], shown, now, detail or None)
        if changed.get("final_data"):
            self.final = changed["final_data"]
            if node == "prepare_consolidated_output":
                set_stage(p, "synthesis", "completed", now)
                # Stored before the report is written, so a failed report cannot lose them.
                await self.save(**_results(ConsolidatedResearch.model_validate(self.final)))
                return
        if result := changed.get("report_result"):
            self.report = result
            status = {"generated": "completed"}.get(result["status"], result["status"])
            set_stage(p, "report", status, now, result["error"])
        await self.save()


# ------------------------------------------------------------------ entry point


async def _claim(task_id: uuid.UUID, deps: ResearchDeps) -> _Task | str:
    """Take the task if it is still queued (one worker wins); otherwise its current status."""
    async with deps.session_factory() as db:
        claimed = (
            await db.execute(
                update(ResearchTask)
                .where(ResearchTask.task_id == task_id, ResearchTask.status == "queued")
                .values(status="running", started_at=deps.now())
                .returning(ResearchTask.task_id)
                .execution_options(synchronize_session=False)
            )
        ).scalar_one_or_none()
        await db.commit()
        row = (
            await db.execute(
                select(ResearchTask)
                .where(ResearchTask.task_id == task_id)
                .options(selectinload(ResearchTask.security))
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None:
            return "missing"
        if claimed is None:
            return row.status
        return _Task(
            row.task_id, row.user_id, row.analysis_period, list(row.requested_agents), row.security
        )


async def run_research(task_id: uuid.UUID, deps: ResearchDeps) -> str:
    """Execute one task to a terminal status. Never raises; returns the final status."""
    task = await _claim(task_id, deps)
    if isinstance(task, str):
        if task == "missing":
            logger.warning("research_task_missing", task_id=str(task_id))
        return task
    log = logger.bind(task_id=str(task_id), symbol=task.security.symbol)
    llm = deps.llm_factory()  # one client per task: it carries the token budget
    rec = _Recorder(deps, task)
    try:
        columns = await _execute(deps, task, rec, llm)
    except Exception as exc:  # last resort: a task must always end in a terminal status
        log.exception("research_task_crashed")
        skip_pending(rec.progress, datetime.now(UTC), "the run stopped")
        columns = {"status": "failed", "error": f"internal error: {type(exc).__name__}"}
    rec.progress["stage"], rec.progress["step"] = columns["status"], None
    if llm:
        rec.progress["llm_usage"] = {
            "input_tokens": llm.usage.input_tokens,
            "output_tokens": llm.usage.output_tokens,
        }
    await rec.save(
        **columns,
        completed_at=deps.now(),
        llm_tokens_used=llm.usage.total_tokens if llm else 0,
    )
    log.info(
        "research_task_finished",
        status=columns["status"],
        llm_calls=llm.usage.calls if llm else 0,
        llm_tokens=llm.usage.total_tokens if llm else 0,
        llm_cost_usd=llm.usage.cost_usd if llm else None,
        llm_budget=llm.max_total_tokens if llm else None,
    )
    return str(columns["status"])


async def _execute(
    deps: ResearchDeps, task: _Task, rec: _Recorder, llm: LLMClient | None
) -> dict[str, Any]:
    """Run the data stage and the graph; returns the final columns of the task row."""
    runner_deps = RunnerDeps(
        session_factory=deps.session_factory,
        registry=deps.registry,
        news_sources=deps.news_sources,
        scorer=deps.scorer,
        llm_factory=lambda: llm,
        now=deps.now,
    )
    await rec.stage("data", "running")
    data = await collect_data(runner_deps, task.security, task.period)
    if not data.usable:
        await rec.stage("data", "failed", "no usable price data and no financial statements")
        skip_pending(rec.progress, datetime.now(UTC), "data stage failed")
        return {"status": "failed", "error": NO_DATA, "data_snapshot_ids": data.snapshot}
    await rec.stage(
        "data", "partial" if data.issues else "completed", "; ".join(data.issues) or None
    )

    agents = deps.agents_factory(runner_deps, deps.settings)
    request = {
        "task_id": str(task.task_id),
        "user_id": str(task.user_id),
        "company_name": task.security.name,
        "ticker": task.security.symbol,
        "market": task.security.exchange,
        "analysis_period": task.period,
        "requested_agents": task.requested,
        "company_profile": data.company_profile,
        "data_snapshot": data.snapshot,
        "started_at": deps.now().isoformat(),
    }
    async with open_checkpointer(get_settings(), str(task.task_id)) as saver:
        graph = build_workflow(agents, saver)
        mode: str
        chunk: Any
        async for mode, chunk in graph.astream(
            request, run_config(str(task.task_id)), stream_mode=["updates", "custom"]
        ):
            if mode == "custom":
                await rec.on_event(chunk)
            else:
                for node, changed in chunk.items():
                    await rec.on_update(node, changed or {})
    if rec.final is None:
        raise RuntimeError("the workflow ended without a consolidated result")
    skip_pending(rec.progress, datetime.now(UTC), "not run")
    return _outcome(ConsolidatedResearch.model_validate(rec.final), rec.report)


def _results(doc: ConsolidatedResearch) -> dict[str, Any]:
    # Rows used by the agents themselves, known only now.
    if doc.news is not None:
        doc.data_snapshot["news_article_ids"] = [str(a.id) for a in doc.news.articles]
    if doc.risk is not None and doc.risk.benchmark:
        doc.data_snapshot["benchmark"] = doc.risk.benchmark
    return {
        "agent_outputs": {
            AGENT_STAGE[a]: o.model_dump(mode="json") for a, o in doc.outputs().items()
        },
        "supervisor_output": doc.model_dump(mode="json"),
        "data_snapshot_ids": doc.data_snapshot,
    }


def _outcome(doc: ConsolidatedResearch, report: dict[str, Any] | None) -> dict[str, Any]:
    """The final columns. 'completed' means the analyses AND the report are finished."""
    error = analysis_error(doc)
    status: str = doc.overall_status
    if status != "failed" and (report is None or report["status"] == "failed"):
        status = "partial"
        why = (report or {}).get("error") or "it was not generated"
        note = f"The report could not be generated: {why}. The analysis results are kept"
        error = f"{error}. {note}" if error else note
    return {"status": status, "error": error, **_results(doc)}


__all__ = ["TERMINAL", "ResearchDeps", "initial_progress", "run_research"]
