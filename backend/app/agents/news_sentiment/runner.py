"""Run the News & Sentiment agent on its own: `await run_news_agent(AgentRequest(...))`."""

from __future__ import annotations

from app.agents.common.runtime import (
    NEWS_DAYS,
    RunnerDeps,
    default_runner_deps,
    resolve_security,
)
from app.agents.common.schemas import AgentRequest
from app.agents.news_sentiment.agent import NewsSentimentAgent
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.services import news_sentiment


async def run_news_agent(
    req: AgentRequest, *, deps: RunnerDeps | None = None, days: int = NEWS_DAYS
) -> NewsSentimentOutput:
    deps = deps or default_runner_deps()
    now = deps.now()
    agent = NewsSentimentAgent(deps.llm_factory(), deps.scorer)
    engine = agent.engines_signature()
    async with deps.session_factory() as db:
        security = await resolve_security(db, req)
        agent_input, _response = await news_sentiment.build_input(
            db,
            deps.news_sources,
            security,
            days=days,
            now=now,
            engine=engine,
            period=req.analysis_period,
        )
        output = await agent.run(agent_input)
        if output.status != "failed":  # cache per-article analyses, as the API does
            await news_sentiment.store_results(db, output, engine, now)
    return output
