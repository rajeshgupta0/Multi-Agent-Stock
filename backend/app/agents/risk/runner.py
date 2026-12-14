"""Run the Risk agent: `await run_risk_agent(AgentRequest(...), UpstreamOutputs(...))`.

The upstream outputs are passed in, never recomputed here. A `None` upstream field means that
agent is unavailable; the Risk agent reports the gap.
"""

from __future__ import annotations

import structlog

from app.agents.common.runtime import RunnerDeps, default_runner_deps, resolve_security
from app.agents.common.schemas import AgentRequest, UpstreamOutputs
from app.agents.risk.agent import RiskAgent
from app.agents.risk.schemas import RiskConfig, RiskInput, RiskOutput
from app.services import agent_inputs, fundamentals, research_inputs

logger = structlog.get_logger(__name__)

UPSTREAM_AGENT_NAMES = {
    "fundamental": "fundamental",
    "technical": "technical",
    "news": "news_sentiment",
}


def upstream_errors(upstream: UpstreamOutputs) -> dict[str, str]:
    errors: dict[str, str] = {}
    for field, agent_name in UPSTREAM_AGENT_NAMES.items():
        out = getattr(upstream, field)
        if out is None:
            errors[agent_name] = f"{agent_name} analysis unavailable"
        elif out.status == "failed":
            errors[agent_name] = out.error or f"{agent_name} analysis failed"
    return errors


async def run_risk_agent(
    req: AgentRequest,
    upstream: UpstreamOutputs,
    *,
    deps: RunnerDeps | None = None,
    config: RiskConfig | None = None,
) -> RiskOutput:
    deps = deps or default_runner_deps()
    async with deps.session_factory() as db:
        security = await resolve_security(db, req)
        data = await research_inputs.risk_price_data(
            db, deps.registry, security, req.analysis_period
        )
        sector, industry = security.sector, security.industry
        try:  # the stored/cached company profile has the sector used for sector risks
            profile = await fundamentals.get_profile(db, deps.registry, security)
            if profile.profile is not None:
                sector = profile.profile.sector or sector
                industry = profile.profile.industry or industry
        except Exception as exc:  # no profile: sector risks report "sector not available"
            logger.info("risk_runner_profile_unavailable", error=type(exc).__name__)
    history = data.history
    agent_input = RiskInput(
        security=agent_inputs.security_ref(security),
        analysis_period=req.analysis_period,
        company_name=security.name,
        sector=sector,
        industry=industry,
        currency=history.currency,
        bars=data.bars,
        price_quality_score=history.validation.quality_score if history.bars else None,
        provenance=research_inputs.price_provenance(history),
        benchmark=data.benchmark,
        benchmark_unavailable_reason=data.benchmark_reason,
        fundamental=upstream.fundamental,
        technical=upstream.technical,
        news=upstream.news,
        agent_errors=upstream_errors(upstream),
        as_of=deps.now().date(),
        config=config or RiskConfig(),
    )
    return await RiskAgent(deps.llm_factory()).run(agent_input)
