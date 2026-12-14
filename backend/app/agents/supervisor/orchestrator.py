"""Research-task orchestrator.

Stages (progress is written to research_tasks.progress after every change, so any process can
stream it):

  data       fetch + validate prices, profile, statements, news (Module 2 services)
  fundamental | technical | news_sentiment   in parallel, each with a timeout
  risk       with the three outputs
  synthesis  Supervisor agent (deterministic merge + guarded executive summary)

The task fails only when there is neither usable price data nor statements, or when no agent
produced a result. A failed or timed-out agent makes the task "partial", never "failed".

Database work happens only on the orchestrator's own session and never concurrently (agents
are pure computation plus the optional LLM); progress writes are serialised with a lock.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.common.schemas import AgentInputBase, AgentOutputBase
from app.agents.fundamental.agent import FundamentalAgent
from app.agents.fundamental.schemas import CompanyFundamentals, FundamentalInput
from app.agents.news_sentiment.agent import NewsSentimentAgent
from app.agents.news_sentiment.finbert import SentimentScorer
from app.agents.news_sentiment.schemas import NewsSentimentInput, NewsSentimentOutput
from app.agents.risk.agent import RiskAgent
from app.agents.risk.schemas import RiskConfig, RiskInput
from app.agents.technical.agent import TechnicalAgent
from app.agents.technical.schemas import TechnicalInput
from app.llm.client import LLMClient
from app.models.market_data import FinancialStatementRow
from app.models.user_data import AgentRun, ResearchTask
from app.providers.news.registry import NewsSources
from app.providers.registry import ProviderRegistry
from app.services import agent_inputs, news_sentiment, research_inputs

from .agent import SupervisorAgent
from .schemas import SOURCE_AGENTS, SourceAgent, SupervisorInput, SupervisorOutput

logger = structlog.get_logger("app.research")

AGENT_TIMEOUT_SECONDS = 120.0
NEWS_DAYS = 30
STAGES: tuple[str, ...] = (
    "data",
    "fundamental",
    "technical",
    "news_sentiment",
    "risk",
    "synthesis",
)
TERMINAL = frozenset({"completed", "partial", "failed"})
# requested_agents uses the short public names; agent outputs use agent_name.
PUBLIC_TO_AGENT: dict[str, SourceAgent] = {
    "fundamental": "fundamental",
    "technical": "technical",
    "news": "news_sentiment",
    "risk": "risk",
}

StageStatus = Literal["pending", "running", "completed", "partial", "failed", "timeout", "skipped"]


class Runnable(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def version(self) -> str: ...

    async def run(self, agent_input: Any) -> Any: ...


@dataclass
class AgentSet:
    """The agents a run uses. Tests inject fakes; production builds the real ones."""

    fundamental: Runnable
    technical: Runnable
    news: Runnable
    risk: Runnable
    supervisor: Runnable


def default_agents(llm: LLMClient | None, scorer: SentimentScorer | None) -> AgentSet:
    return AgentSet(
        fundamental=FundamentalAgent(llm),
        technical=TechnicalAgent(llm),
        news=NewsSentimentAgent(llm, scorer),
        risk=RiskAgent(llm),
        supervisor=SupervisorAgent(llm),
    )


@dataclass
class ResearchDeps:
    session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    registry: ProviderRegistry
    news_sources: NewsSources
    scorer: SentimentScorer | None
    llm_factory: Callable[[], LLMClient | None]
    agents_factory: Callable[[LLMClient | None, SentimentScorer | None], AgentSet] = default_agents
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    agent_timeout: float = AGENT_TIMEOUT_SECONDS


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def initial_progress(requested: list[str]) -> dict[str, Any]:
    wanted = {PUBLIC_TO_AGENT[a] for a in requested}
    stages: dict[str, dict[str, Any]] = {}
    for s in STAGES:
        skipped = s in SOURCE_AGENTS and s not in wanted
        stages[s] = {
            "status": "skipped" if skipped else "pending",
            "started_at": None,
            "finished_at": None,
            "duration_ms": None,
            "detail": "not requested" if skipped else None,
        }
    return {"seq": 0, "stage": "queued", "stages": stages, "updated_at": None}


class _Progress:
    """Mutates task.progress and commits; serialised by a lock."""

    def __init__(self, db: AsyncSession, task: ResearchTask, now: Callable[[], datetime]) -> None:
        self.db, self.task, self.now = db, task, now
        self.lock = asyncio.Lock()
        self.t0: dict[str, float] = {}

    async def _save(self) -> None:
        p = dict(self.task.progress)
        p["seq"] = int(p.get("seq", 0)) + 1
        p["updated_at"] = _iso(self.now())
        self.task.progress = p  # reassign so SQLAlchemy sees the JSONB change
        await self.db.commit()

    async def start(self, stage: str) -> None:
        async with self.lock:
            self.t0[stage] = time.perf_counter()
            st = dict(self.task.progress["stages"][stage])
            st.update(status="running", started_at=_iso(self.now()))
            self._set(stage, st, current=stage)
            await self._save()

    async def finish(self, stage: str, status: StageStatus, detail: str | None = None) -> None:
        async with self.lock:
            st = dict(self.task.progress["stages"][stage])
            started = self.t0.get(stage)
            st.update(
                status=status,
                finished_at=_iso(self.now()),
                duration_ms=int((time.perf_counter() - started) * 1000) if started else None,
                detail=detail,
            )
            self._set(stage, st)
            await self._save()

    def _set(self, stage: str, value: dict[str, Any], current: str | None = None) -> None:
        p = dict(self.task.progress)
        stages = dict(p["stages"])
        stages[stage] = value
        p["stages"] = stages
        if current:
            p["stage"] = current
        self.task.progress = p


@dataclass
class _Inputs:
    fundamental: FundamentalInput | None = None
    company: CompanyFundamentals | None = None
    technical: TechnicalInput | None = None
    news: NewsSentimentInput | None = None
    risk_data: research_inputs.RiskPriceData | None = None
    errors: dict[str, str] = field(default_factory=dict)
    snapshot: dict[str, Any] = field(default_factory=dict)
    news_engine: str | None = None


def _err(exc: BaseException) -> str:
    message = getattr(exc, "message", None) or str(exc)
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


async def _data_stage(
    db: AsyncSession,
    deps: ResearchDeps,
    task: ResearchTask,
    agents: AgentSet,
    wanted: set[SourceAgent],
) -> _Inputs:
    security = task.security
    period: research_inputs.Period = task.analysis_period  # type: ignore[assignment]
    x = _Inputs()
    now = deps.now()

    async def attempt(name: str, fn: Callable[[AsyncSession], Awaitable[None]]) -> None:
        # Each part gets its own session: a failure (and its rollback) stays isolated from the
        # task's session and from the other parts.
        try:
            async with deps.session_factory() as part_db:
                await fn(part_db)
        except Exception as exc:  # one data source failing must not stop the others
            x.errors[name] = f"data unavailable: {_err(exc)}"
            logger.warning("research_data_failed", part=name, error=x.errors[name])

    async def fundamentals(s: AsyncSession) -> None:
        x.fundamental, x.company, _peers = await research_inputs.fundamental_input(
            s, deps.registry, security, period
        )

    async def technical(s: AsyncSession) -> None:
        x.technical, history = await research_inputs.technical_input(
            s, deps.registry, security, period
        )
        x.snapshot["prices_warmup"] = _price_ref(history)

    async def risk_prices(s: AsyncSession) -> None:
        x.risk_data = await research_inputs.risk_price_data(s, deps.registry, security, period)
        x.snapshot["prices"] = _price_ref(x.risk_data.history)
        if x.risk_data.benchmark is not None:
            x.snapshot["benchmark"] = {
                "symbol": x.risk_data.benchmark.symbol,
                "bars": len(x.risk_data.benchmark.bars),
            }

    async def news(s: AsyncSession) -> None:
        engine = getattr(agents.news, "engines_signature", lambda: "unknown")()
        x.news_engine = engine
        x.news, _response = await news_sentiment.build_input(
            s, deps.news_sources, security, days=NEWS_DAYS, now=now, engine=engine, period=period
        )
        x.snapshot["news_article_ids"] = [str(a.id) for a in x.news.articles]

    # Fundamentals are also needed by Risk (sector, financial flags); prices by Technical/Risk.
    if wanted & {"fundamental", "risk"}:
        await attempt("fundamental", fundamentals)
    if "technical" in wanted:
        await attempt("technical", technical)
    if wanted & {"risk"} or not x.technical:
        await attempt("risk", risk_prices)
    if wanted & {"news_sentiment", "risk"}:
        await attempt("news_sentiment", news)

    rows = await db.execute(
        select(FinancialStatementRow.id).where(
            FinancialStatementRow.security_id == security.security_id
        )
    )
    x.snapshot["statement_ids"] = [str(r) for r in rows.scalars().all()]
    return x


def _price_ref(history: Any) -> dict[str, Any]:
    return {
        "security_id": str(history.security.security_id),
        "interval": history.interval,
        "start": history.start.isoformat(),
        "end": history.end.isoformat(),
        "bars": len(history.bars),
        "source": history.provenance.source,
        "retrieved_at": (
            history.provenance.retrieved_at.isoformat() if history.provenance.retrieved_at else None
        ),
    }


def _has_prices(x: _Inputs) -> bool:
    return bool((x.technical and x.technical.bars) or (x.risk_data and x.risk_data.bars))


async def _record_run(
    db: AsyncSession,
    task_id: uuid.UUID,
    name: str,
    version: str | None,
    status: str,
    started: datetime,
    finished: datetime,
    out: AgentOutputBase | None,
    error: str | None,
) -> None:
    db.add(
        AgentRun(
            task_id=task_id,
            agent_name=name,
            agent_version=version,
            status=status,
            started_at=started,
            finished_at=finished,
            duration_ms=int((finished - started).total_seconds() * 1000),
            error=error,
            output=out.model_dump(mode="json") if out is not None else None,
        )
    )


async def run_research(task_id: uuid.UUID, deps: ResearchDeps) -> str:
    """Execute one task to a terminal status. Never raises; returns the final status."""
    async with deps.session_factory() as db:
        task = (
            await db.execute(
                select(ResearchTask)
                .where(ResearchTask.task_id == task_id)
                .options(selectinload(ResearchTask.security))
            )
        ).scalar_one_or_none()
        if task is None:
            logger.warning("research_task_missing", task_id=str(task_id))
            return "missing"
        if task.status in TERMINAL or task.status == "running":
            return task.status
        log = logger.bind(task_id=str(task_id), symbol=task.security.symbol)
        llm = deps.llm_factory()
        try:
            status = await _execute(db, deps, task, llm, log)
        except Exception as exc:  # last resort: a task must always end in a terminal status
            log.exception("research_task_crashed")
            await db.rollback()
            await db.refresh(task)
            task.status = "failed"
            task.error = f"internal error: {type(exc).__name__}"
            task.completed_at = deps.now()
            status = "failed"
        if llm is not None:
            task.llm_tokens_used = llm.usage.input_tokens + llm.usage.output_tokens
        p = dict(task.progress)
        p["stage"] = status
        p["seq"] = int(p.get("seq", 0)) + 1
        p["updated_at"] = _iso(deps.now())
        task.progress = p
        await db.commit()
        log.info(
            "research_task_finished",
            status=status,
            llm_calls=llm.usage.calls if llm else 0,
            llm_tokens=task.llm_tokens_used,
            llm_cost_usd=llm.usage.cost_usd if llm else None,
            llm_budget=llm.max_total_tokens if llm else None,
        )
        return status


async def _execute(
    db: AsyncSession, deps: ResearchDeps, task: ResearchTask, llm: LLMClient | None, log: Any
) -> str:
    agents = deps.agents_factory(llm, deps.scorer)
    wanted = {PUBLIC_TO_AGENT[a] for a in task.requested_agents}
    task.status = "running"
    task.started_at = deps.now()
    task.progress = initial_progress(task.requested_agents)
    await db.commit()
    progress = _Progress(db, task, deps.now)

    # ---- a. data
    await progress.start("data")
    inputs = await _data_stage(db, deps, task, agents, wanted)
    task.data_snapshot_ids = inputs.snapshot
    if not _has_prices(inputs) and not research_inputs.statements_usable(inputs.company):
        await progress.finish("data", "failed", "no usable price data and no financial statements")
        for s in STAGES[1:]:
            if task.progress["stages"][s]["status"] == "pending":
                await progress.finish(s, "skipped", "data stage failed")
        task.status = "failed"
        task.error = "No usable price data and no financial statements for this security."
        task.completed_at = deps.now()
        return "failed"
    gaps = "; ".join(f"{k}: {v}" for k, v in inputs.errors.items())
    await progress.finish("data", "partial" if inputs.errors else "completed", gaps or None)

    outputs: dict[str, AgentOutputBase] = {}
    errors: dict[str, str] = {}

    async def run_agent(
        name: SourceAgent, agent: Runnable, agent_input: AgentInputBase | None
    ) -> None:
        if name not in wanted:
            return
        await progress.start(name)
        started = deps.now()
        out: AgentOutputBase | None = None
        status: str
        if agent_input is None:
            errors[name] = inputs.errors.get(name, "input data unavailable")
            status = "failed"
        else:
            try:
                out = await asyncio.wait_for(agent.run(agent_input), timeout=deps.agent_timeout)
                status = out.status if out is not None else "failed"
                if out is not None and out.status == "failed":
                    errors[name] = out.error or "agent failed"
            except TimeoutError:
                errors[name] = f"timed out after {deps.agent_timeout:.0f} s"
                status = "timeout"
            except Exception as exc:  # BaseAgent.run never raises; fakes might
                errors[name] = _err(exc)
                status = "failed"
        if out is not None:
            outputs[name] = out
        async with progress.lock:
            await _record_run(
                db,
                task.task_id,
                name,
                getattr(agent, "version", None),
                status,
                started,
                deps.now(),
                out,
                errors.get(name),
            )
        await progress.finish(name, status, errors.get(name))  # type: ignore[arg-type]

    # ---- b. fundamental / technical / news in parallel
    await asyncio.gather(
        run_agent("fundamental", agents.fundamental, inputs.fundamental),
        run_agent("technical", agents.technical, inputs.technical),
        run_agent("news_sentiment", agents.news, inputs.news),
    )
    news_out = outputs.get("news_sentiment")
    if (
        isinstance(news_out, NewsSentimentOutput)
        and news_out.status != "failed"
        and inputs.news_engine
    ):
        try:
            async with deps.session_factory() as store_db:
                await news_sentiment.store_results(
                    store_db, news_out, inputs.news_engine, deps.now()
                )
        except Exception as exc:  # caching analyses is an optimisation, never fatal
            log.warning("research_news_store_failed", error=_err(exc))

    # ---- c. risk
    risk_input: RiskInput | None = None
    if "risk" in wanted and inputs.risk_data is not None and inputs.risk_data.bars:
        rd = inputs.risk_data
        profile = inputs.company.profile if inputs.company else None
        agent_errors = {
            a: errors.get(a) or inputs.errors.get(a) or ("not requested" if a not in wanted else "")
            for a in ("fundamental", "technical", "news_sentiment")
        }
        risk_input = RiskInput(
            security=agent_inputs.security_ref(task.security),
            analysis_period=task.analysis_period,  # type: ignore[arg-type]
            company_name=task.security.name,
            sector=(profile.sector if profile else None) or task.security.sector,
            industry=(profile.industry if profile else None) or task.security.industry,
            currency=rd.history.currency,
            bars=rd.bars,
            price_quality_score=rd.history.validation.quality_score,
            provenance=research_inputs.price_provenance(rd.history),
            benchmark=rd.benchmark,
            benchmark_unavailable_reason=rd.benchmark_reason,
            fundamental=outputs.get("fundamental"),  # type: ignore[arg-type]
            technical=outputs.get("technical"),  # type: ignore[arg-type]
            news=outputs.get("news_sentiment"),  # type: ignore[arg-type]
            statements=inputs.company,
            agent_errors={k: v for k, v in agent_errors.items() if v},
            as_of=deps.now().date(),
            config=RiskConfig(),
        )
    elif "risk" in wanted:
        inputs.errors.setdefault("risk", "no usable price history for risk metrics")
    await run_agent("risk", agents.risk, risk_input)

    task.agent_outputs = {k: v.model_dump(mode="json") for k, v in outputs.items()}
    await db.commit()

    # ---- d. synthesis
    await progress.start("synthesis")
    sup_input = SupervisorInput(
        security=agent_inputs.security_ref(task.security),
        analysis_period=task.analysis_period,  # type: ignore[arg-type]
        company_name=task.security.name,
        requested_agents=[a for a in SOURCE_AGENTS if a in wanted],
        fundamental=outputs.get("fundamental"),  # type: ignore[arg-type]
        technical=outputs.get("technical"),  # type: ignore[arg-type]
        news=outputs.get("news_sentiment"),  # type: ignore[arg-type]
        risk=outputs.get("risk"),  # type: ignore[arg-type]
        agent_errors=errors,
    )
    sup: SupervisorOutput = await agents.supervisor.run(sup_input)
    task.supervisor_output = sup.model_dump(mode="json")
    await progress.finish(
        "synthesis",
        "failed" if sup.status == "failed" and sup.coverage is None else "completed",
        sup.error,
    )

    # ---- e. status
    failed = sup.coverage.failed if sup.coverage else sorted(wanted)
    succeeded = sup.coverage.succeeded if sup.coverage else []
    if not succeeded:
        task.status = "failed"
        task.error = "No agent produced results: " + "; ".join(
            f"{a}: {errors.get(a, 'failed')}" for a in failed
        )
    elif failed:
        task.status = "partial"
        task.error = "Agents not available: " + "; ".join(
            f"{a} ({errors.get(a, 'failed')})" for a in failed
        )
    else:
        task.status = "completed"
        task.error = None
    task.completed_at = deps.now()
    log.info("research_task_status", status=task.status, failed=failed)
    return task.status
