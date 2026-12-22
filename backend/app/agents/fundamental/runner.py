"""Run the Fundamental agent on its own: `await run_fundamental_agent(AgentRequest(...))`."""

from __future__ import annotations

from app.agents.common.runtime import RunnerDeps, default_runner_deps, resolve_security
from app.agents.common.schemas import AgentRequest
from app.agents.fundamental.agent import FundamentalAgent
from app.agents.fundamental.schemas import FundamentalOutput
from app.services import research_inputs


async def run_fundamental_agent(
    req: AgentRequest, *, deps: RunnerDeps | None = None
) -> FundamentalOutput:
    deps = deps or default_runner_deps()
    async with deps.session_factory() as db:
        security = await resolve_security(db, req)
        agent_input, _company, _peers = await research_inputs.fundamental_input(
            db, deps.registry, security, req.analysis_period
        )
    return await FundamentalAgent(deps.llm_factory()).run(agent_input)
