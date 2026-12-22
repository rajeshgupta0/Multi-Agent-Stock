"""AgentRegistry: everything the workflow's nodes call, injected so tests can swap in fakes."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.agents.common.runtime import RunnerDeps, default_runner_deps
from app.agents.common.schemas import AgentRequest, UpstreamOutputs
from app.agents.fundamental.runner import run_fundamental_agent
from app.agents.news_sentiment.runner import run_news_agent
from app.agents.risk.runner import run_risk_agent
from app.agents.technical.runner import run_technical_agent
from app.core.errors import AppError
from app.core.markets import Exchange
from app.models.security import Security
from app.reports.workflow import make_reporter
from app.services import search_service

from .state import SupervisorSettings

Runner = Callable[[AgentRequest], Awaitable[Any]]
RiskRunner = Callable[[AgentRequest, UpstreamOutputs], Awaitable[Any]]
# (ticker, company_name, market) -> resolved security; raises UnresolvedCompanyError
Resolver = Callable[[str, str, str], Awaitable[dict[str, Any]]]
# ConsolidatedResearch (as JSON) -> {status, error, report_id}. Module 8 (app/reports) does the
# work; it raises when no report could be stored.
Reporter = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class UnresolvedCompanyError(Exception):
    """The request does not identify one listed security."""


@dataclass
class AgentRegistry:
    fundamental: Runner
    technical: Runner
    news: Runner
    risk: RiskRunner
    resolve: Resolver
    report: Reporter
    settings: SupervisorSettings = field(default_factory=SupervisorSettings.from_settings)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep


def _security_dict(s: Security) -> dict[str, Any]:
    return {
        "security_id": str(s.security_id),
        "symbol": s.symbol,
        "name": s.name,
        "exchange": s.exchange,
        "currency": s.currency,
        "provider_symbol": s.provider_symbol,
    }


def make_resolver(deps: RunnerDeps) -> Resolver:
    async def resolve(ticker: str, company_name: str, market: str) -> dict[str, Any]:
        exchange = Exchange(market)
        async with deps.session_factory() as db:
            try:
                if not ticker:
                    ticker = await _ticker_by_name(db, deps, company_name, exchange)
                security = await search_service.resolve_security(
                    db, deps.registry, ticker, exchange
                )
            except AppError as exc:
                raise UnresolvedCompanyError(exc.message) from exc
            return _security_dict(security)

    return resolve


async def _ticker_by_name(db: Any, deps: RunnerDeps, name: str, exchange: Exchange) -> str:
    """Only an unambiguous match is accepted; the Supervisor never guesses a company."""
    found = (
        await search_service.search_securities(db, deps.registry, name, frozenset({exchange}))
    ).results
    exact = [m for m in found if m.name.casefold() == name.strip().casefold()]
    candidates = exact or found
    if len(candidates) != 1:
        what = "matches several companies" if candidates else "matches no listed company"
        raise UnresolvedCompanyError(f"'{name}' {what} on {exchange.value}")
    return candidates[0].symbol


def default_registry(
    deps: RunnerDeps | None = None, settings: SupervisorSettings | None = None
) -> AgentRegistry:
    d = deps or default_runner_deps()
    return AgentRegistry(
        fundamental=lambda req: run_fundamental_agent(req, deps=d),
        technical=lambda req: run_technical_agent(req, deps=d),
        news=lambda req: run_news_agent(req, deps=d),
        risk=lambda req, upstream: run_risk_agent(req, upstream, deps=d),
        resolve=make_resolver(d),
        report=make_reporter(d),
        settings=settings or SupervisorSettings.from_settings(),
    )
