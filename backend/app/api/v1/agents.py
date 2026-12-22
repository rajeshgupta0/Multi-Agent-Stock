from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.fundamental.agent import FundamentalAgent
from app.agents.fundamental.schemas import (
    CompanyFundamentals,
    FundamentalOutput,
    FxConversion,
)
from app.agents.news_sentiment.agent import NewsSentimentAgent
from app.agents.news_sentiment.finbert import SentimentScorer, get_finbert
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.registry import list_agents
from app.agents.risk.agent import RiskAgent
from app.agents.risk.schemas import RiskConfig, RiskInput, RiskOutput
from app.agents.technical.agent import TechnicalAgent
from app.agents.technical.schemas import TechnicalConfig, TechnicalOutput
from app.api.v1.deps import agent_run_limited, get_current_user, get_now
from app.core.errors import AppError
from app.core.markets import Exchange, Symbol
from app.db.session import get_db
from app.llm.client import get_llm_client
from app.models.security import Security
from app.models.user import User
from app.providers.news.registry import NewsSources, get_news_sources
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.services import (
    agent_inputs,
    news,
    news_sentiment,
    research_inputs,
    search_service,
    user_data_service,
)

router = APIRouter(prefix="/agents", tags=["agents"])

Period = research_inputs.Period


class AgentInfo(BaseModel):
    name: str
    version: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class AgentList(BaseModel):
    agents: list[AgentInfo]


@router.get("", response_model=AgentList)
async def get_agents(_: User = Depends(get_current_user)) -> AgentList:
    return AgentList(agents=[AgentInfo.model_validate(a) for a in list_agents()])


class PeerRef(BaseModel):
    exchange: Exchange
    symbol: Symbol


class FundamentalRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exchange: Exchange
    symbol: Symbol
    period: Period | None = None
    peers: list[PeerRef] | None = Field(default=None, max_length=agent_inputs.MAX_PEERS)
    fx: FxConversion | None = None


class TechnicalRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exchange: Exchange
    symbol: Symbol
    period: Period | None = None
    config: TechnicalConfig | None = None


async def _security(db: AsyncSession, exchange: Exchange, symbol: str) -> Security:
    security = await search_service.get_security(db, symbol, exchange)
    if security is None:
        raise AppError(
            404,
            "SECURITY_NOT_FOUND",
            f"No listed security {symbol.upper()} found on {exchange.value}",
        )
    return security


async def _period(db: AsyncSession, user: User, period: Period | None) -> Period:
    if period:
        return period
    pref = (await user_data_service.get_or_create_preferences(db, user.user_id)).analysis_period
    return cast(Period, pref)


async def fundamental_output(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    period: Period,
    peers: list[PeerRef] | None = None,
    fx: FxConversion | None = None,
) -> tuple[FundamentalOutput, CompanyFundamentals]:
    explicit = [(p.exchange.value, p.symbol) for p in peers] if peers else None
    agent_input, company, _peers = await research_inputs.fundamental_input(
        db, registry, security, period, explicit, fx
    )
    return await FundamentalAgent(get_llm_client()).run(agent_input), company


async def technical_output(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    period: Period,
    config: TechnicalConfig | None = None,
) -> TechnicalOutput:
    agent_input, _history = await research_inputs.technical_input(
        db, registry, security, period, config
    )
    return await TechnicalAgent(get_llm_client()).run(agent_input)


def get_sentiment_scorer() -> SentimentScorer | None:
    """FinBERT scorer, or None when not installed/disabled. A dependency so tests can mock it."""
    return get_finbert()


async def news_output(
    db: AsyncSession,
    sources: NewsSources,
    scorer: SentimentScorer | None,
    security: Security,
    days: int,
    now: datetime,
    period: Period = "1Y",
) -> NewsSentimentOutput:
    agent = NewsSentimentAgent(get_llm_client(), scorer)
    engine = agent.engines_signature()
    agent_input, _response = await news_sentiment.build_input(
        db, sources, security, days=days, now=now, engine=engine, period=period
    )
    output = await agent.run(agent_input)
    if output.status != "failed":
        await news_sentiment.store_results(db, output, engine, now)
    return output


@router.post("/fundamental/run", response_model=FundamentalOutput)
async def run_fundamental(
    body: FundamentalRunRequest,
    user: User = Depends(agent_run_limited),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> FundamentalOutput:
    security = await _security(db, body.exchange, body.symbol)
    period = await _period(db, user, body.period)
    output, _company = await fundamental_output(db, registry, security, period, body.peers, body.fx)
    return output


@router.post("/technical/run", response_model=TechnicalOutput)
async def run_technical(
    body: TechnicalRunRequest,
    user: User = Depends(agent_run_limited),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> TechnicalOutput:
    security = await _security(db, body.exchange, body.symbol)
    period = await _period(db, user, body.period)
    return await technical_output(db, registry, security, period, body.config)


class NewsRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exchange: Exchange
    symbol: Symbol
    days: int = 30


def _check_days(days: int) -> None:
    if days not in news.WINDOWS:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"days must be one of {', '.join(str(w) for w in news.WINDOWS)}",
            {"days": days},
        )


@router.post("/news/run", response_model=NewsSentimentOutput)
async def run_news(
    body: NewsRunRequest,
    user: User = Depends(agent_run_limited),
    db: AsyncSession = Depends(get_db),
    sources: NewsSources = Depends(get_news_sources),
    scorer: SentimentScorer | None = Depends(get_sentiment_scorer),
    now: datetime = Depends(get_now),
) -> NewsSentimentOutput:
    _check_days(body.days)
    security = await _security(db, body.exchange, body.symbol)
    period = await _period(db, user, None)
    return await news_output(db, sources, scorer, security, body.days, now, period)


class RiskRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exchange: Exchange
    symbol: Symbol
    period: Period | None = None
    news_days: int = 30
    config: RiskConfig | None = None


def _error(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.message
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


@router.post("/risk/run", response_model=RiskOutput)
async def run_risk(
    body: RiskRunRequest,
    user: User = Depends(agent_run_limited),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
    sources: NewsSources = Depends(get_news_sources),
    scorer: SentimentScorer | None = Depends(get_sentiment_scorer),
    now: datetime = Depends(get_now),
) -> RiskOutput:
    """Runs the Fundamental, Technical and News agents (each may fail independently), fetches
    the benchmark, then the Risk agent."""
    _check_days(body.news_days)
    security = await _security(db, body.exchange, body.symbol)
    period = await _period(db, user, body.period)
    errors: dict[str, str] = {}

    data = await research_inputs.risk_price_data(db, registry, security, period)
    history, bars = data.history, data.bars
    benchmark, bench_reason = data.benchmark, data.benchmark_reason

    fundamental: FundamentalOutput | None = None
    company: CompanyFundamentals | None = None
    try:
        fundamental, company = await fundamental_output(db, registry, security, period)
    except Exception as exc:  # one agent's input failure must not stop the risk analysis
        errors["fundamental"] = _error(exc)
    technical: TechnicalOutput | None = None
    try:
        technical = await technical_output(db, registry, security, period)
    except Exception as exc:
        errors["technical"] = _error(exc)
    news_out: NewsSentimentOutput | None = None
    try:
        news_out = await news_output(db, sources, scorer, security, body.news_days, now, period)
    except Exception as exc:
        errors["news_sentiment"] = _error(exc)
    for name, out in (
        ("fundamental", fundamental),
        ("technical", technical),
        ("news_sentiment", news_out),
    ):
        if out is not None and out.status == "failed" and out.error:
            errors.setdefault(name, out.error)

    profile = company.profile if company else None
    agent_input = RiskInput(
        security=agent_inputs.security_ref(security),
        analysis_period=period,
        company_name=security.name,
        sector=(profile.sector if profile else None) or security.sector,
        industry=(profile.industry if profile else None) or security.industry,
        currency=history.currency,
        bars=bars,
        price_quality_score=history.validation.quality_score if history.bars else None,
        provenance=research_inputs.price_provenance(history),
        benchmark=benchmark,
        benchmark_unavailable_reason=bench_reason,
        fundamental=fundamental,
        technical=technical,
        news=news_out,
        statements=company,
        agent_errors=errors,
        as_of=now.date(),
        config=body.config or RiskConfig(),
    )
    return await RiskAgent(get_llm_client()).run(agent_input)
