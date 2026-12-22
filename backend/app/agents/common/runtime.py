"""Shared plumbing for the agent runners (app/agents/<agent>/runner.py).

A runner turns an `AgentRequest` into the agent's input using the same Module 2 services the API
uses, then calls the agent. Dependencies (DB sessions, providers, news sources, FinBERT, LLM) come
from `RunnerDeps`; by default the application's real ones, tests pass their own.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.schemas import AgentRequest, UpstreamOutputs
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.finbert import SentimentScorer
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.technical.schemas import TechnicalOutput
from app.core.markets import Exchange
from app.llm.client import LLMClient
from app.models.security import Security
from app.providers.news.registry import NewsSources
from app.providers.registry import ProviderRegistry
from app.services import search_service

# The envelope names the concrete outputs, which import common.schemas: resolve them here.
UpstreamOutputs.model_rebuild(
    _types_namespace={
        "FundamentalOutput": FundamentalOutput,
        "TechnicalOutput": TechnicalOutput,
        "NewsSentimentOutput": NewsSentimentOutput,
    }
)

NEWS_DAYS = 30  # news window used by the research run (docs/agents.md)


class AgentInputError(ValueError):
    """The request cannot be turned into an agent input (bad ticker/market, unknown symbol).
    Not retryable: the Supervisor classifies it as 'invalid_input'."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class RunnerDeps:
    session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    registry: ProviderRegistry
    news_sources: NewsSources
    scorer: SentimentScorer | None
    llm_factory: Callable[[], LLMClient | None]
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))


def default_runner_deps() -> RunnerDeps:
    from app.agents.news_sentiment.finbert import get_finbert
    from app.db.session import get_sessionmaker
    from app.llm.client import get_llm_client
    from app.providers.news.registry import get_news_sources
    from app.providers.registry import get_provider_registry

    return RunnerDeps(
        session_factory=get_sessionmaker(),
        registry=get_provider_registry(),
        news_sources=get_news_sources(),
        scorer=get_finbert(),
        llm_factory=get_llm_client,
    )


async def resolve_security(db: AsyncSession, req: AgentRequest) -> Security:
    security = await search_service.get_security(db, req.ticker, Exchange(req.market))
    if security is None:
        raise AgentInputError(
            "SECURITY_NOT_FOUND", f"No listed security {req.ticker.upper()} found on {req.market}"
        )
    return security
