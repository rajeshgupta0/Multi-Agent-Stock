"""ConsolidatedResearch: the Supervisor's only product and Module 8's only input.

It holds the validated agent outputs unchanged, plus what the Supervisor knows about the run
(status, errors, retries, conflicts, gaps, sources). It has no executive summary and no report
text; those are written by app/reports (CLAUDE.md rule 14).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.common.schemas import DISCLAIMER, AgentOutputBase
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.schemas import RiskOutput
from app.agents.technical.schemas import TechnicalOutput

from .conflicts import ResearchConflict
from .errors import sanitize
from .state import ALL_AGENTS, AgentName, AgentStatus, ResearchState

OverallStatus = Literal["completed", "partial", "failed"]
NOT_REQUESTED = "not requested"


class AgentErrorEntry(BaseModel):
    kind: str
    message: str
    attempt: int
    at: str


class UnavailableSection(BaseModel):
    agent: AgentName
    reason: str


class SourceRecord(BaseModel):
    source: str
    source_url: str | None = None
    retrieved_at: datetime
    as_of_date: date | None = None
    used_by: list[AgentName] = Field(default_factory=list)


class CompanyProfileInfo(BaseModel):
    sector: str | None = None
    industry: str | None = None
    country: str | None = None
    website: str | None = None
    description: str | None = None
    source: str | None = None
    retrieved_at: datetime | None = None


class ConsolidatedResearch(BaseModel):
    task_id: str
    company: str
    ticker: str
    market: str
    currency: str | None  # None only when the company could not be resolved
    analysis_period: str
    generated_at: datetime
    overall_status: OverallStatus
    reason: str | None = None  # why the run failed as a whole
    agent_status: dict[AgentName, AgentStatus] = Field(default_factory=dict)
    agent_errors: dict[AgentName, list[AgentErrorEntry]] = Field(default_factory=dict)
    retry_count: dict[AgentName, int] = Field(default_factory=dict)
    fundamental: FundamentalOutput | None = None
    technical: TechnicalOutput | None = None
    news: NewsSentimentOutput | None = None
    risk: RiskOutput | None = None
    conflicts: list[ResearchConflict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    unavailable_sections: list[UnavailableSection] = Field(default_factory=list)
    provenance: list[SourceRecord] = Field(default_factory=list)
    # Collected before the agents run; passed through so the report needs no other input.
    company_profile: CompanyProfileInfo | None = None
    data_snapshot: dict[str, Any] = Field(default_factory=dict)
    disclaimer: str = DISCLAIMER

    def outputs(self) -> dict[AgentName, AgentOutputBase]:
        """The available outputs, in the fixed agent order."""
        found: dict[AgentName, AgentOutputBase] = {}
        for agent in ALL_AGENTS:
            out: AgentOutputBase | None = getattr(self, agent)
            if out is not None:
                found[agent] = out
        return found

    def unavailable_reason(self, agent: AgentName) -> str:
        return next(
            (u.reason for u in self.unavailable_sections if u.agent == agent), "no result stored"
        )


def analysis_error(doc: ConsolidatedResearch) -> str | None:
    """What to tell the user about agents that gave no result; None when all did."""
    lost = [u for u in doc.unavailable_sections if doc.agent_status.get(u.agent) != "skipped"]
    reasons = "; ".join(f"{u.agent.capitalize()} ({u.reason})" for u in lost)
    if doc.overall_status == "failed":
        return f"No agent produced results: {reasons}" if doc.agent_errors else doc.reason
    return f"Agents not available: {reasons}" if lost else None


def overall_status(status: Mapping[Any, str]) -> OverallStatus:
    """completed: every requested agent valid; partial: some valid; failed: none valid.
    Agents the user did not request ('skipped') do not count either way."""
    requested = [s for s in status.values() if s != "skipped"]
    valid = [s for s in requested if s == "completed"]
    if not valid:
        return "failed"
    return "completed" if len(valid) == len(requested) else "partial"


def last_reason(errors: list[dict[str, Any]] | None) -> str:
    return sanitize(str(errors[-1]["message"])) if errors else "no result"


def collect_provenance(outputs: dict[AgentName, AgentOutputBase]) -> list[SourceRecord]:
    """Every source once (name + URL), with the first retrieval time and the agents using it.
    News articles are sources too."""
    found: dict[tuple[str, str | None], SourceRecord] = {}

    def add(
        agent: AgentName, source: str, url: str | None, at: datetime, as_of: date | None
    ) -> None:
        rec = found.setdefault(
            (source, url),
            SourceRecord(source=source, source_url=url, retrieved_at=at, as_of_date=as_of),
        )
        if agent not in rec.used_by:
            rec.used_by.append(agent)

    for agent, out in outputs.items():
        for p in out.provenance:
            add(agent, p.source, p.source_url, p.retrieved_at, p.as_of_date)
        if isinstance(out, NewsSentimentOutput):
            for a in out.articles:
                published = a.published_at.date() if a.published_at else None
                add(agent, a.source_name or a.provider, a.url, a.retrieved_at, published)
    return list(found.values())


def consolidate(state: ResearchState, *, reason: str | None = None) -> ConsolidatedResearch:
    """Build the hand-off from the final state. Never fills in a missing agent."""
    status = dict(state.get("agent_status") or {})
    errors = state.get("errors") or {}
    security = state.get("security") or {}
    results = {
        a: state.get(f"{a}_result") if status.get(a) == "completed" else None for a in ALL_AGENTS
    }
    overall = overall_status(status)
    if overall == "failed" and reason is None:
        reason = "No agent produced a valid result."
    doc = ConsolidatedResearch(
        task_id=state.get("task_id", ""),
        company=security.get("name") or state.get("company_name", ""),
        ticker=security.get("symbol") or state.get("ticker", ""),
        market=security.get("exchange") or state.get("market", ""),
        currency=security.get("currency"),
        analysis_period=state.get("analysis_period", ""),
        generated_at=datetime.now(UTC),
        overall_status=overall,
        reason=reason,
        agent_status=status,  # type: ignore[arg-type]
        agent_errors={
            a: [  # type: ignore[misc]
                AgentErrorEntry(**{**e, "message": sanitize(str(e["message"]))}) for e in items
            ]
            for a, items in errors.items()
        },
        retry_count=state.get("retry_count") or {},  # type: ignore[arg-type]
        **results,  # type: ignore[arg-type]
        conflicts=state.get("conflicts") or [],  # type: ignore[arg-type]
        warnings=state.get("warnings") or [],
        unavailable_sections=[
            UnavailableSection(
                agent=a,
                reason=NOT_REQUESTED if status.get(a) == "skipped" else last_reason(errors.get(a)),
            )
            for a in ALL_AGENTS
            if results[a] is None
        ],
        company_profile=state.get("company_profile"),  # type: ignore[arg-type]
        data_snapshot=state.get("data_snapshot") or {},
    )
    doc.provenance = collect_provenance(doc.outputs())
    return doc
