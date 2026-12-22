"""Run the Technical agent on its own: `await run_technical_agent(AgentRequest(...))`."""

from __future__ import annotations

from app.agents.common.runtime import RunnerDeps, default_runner_deps, resolve_security
from app.agents.common.schemas import AgentRequest
from app.agents.technical.agent import TechnicalAgent
from app.agents.technical.schemas import TechnicalOutput
from app.services import research_inputs


async def run_technical_agent(
    req: AgentRequest, *, deps: RunnerDeps | None = None
) -> TechnicalOutput:
    deps = deps or default_runner_deps()
    async with deps.session_factory() as db:
        security = await resolve_security(db, req)
        agent_input, _history = await research_inputs.technical_input(
            db, deps.registry, security, req.analysis_period
        )
    return await TechnicalAgent(deps.llm_factory()).run(agent_input)
