"""The Supervisor workflow as a LangGraph StateGraph (Module 7).

    python -m app.supervisor.workflow --mermaid     prints the diagram (docs/supervisor-workflow.md)

Fundamental, Technical and News do not depend on each other, so they run in parallel. Risk
compares their outputs, so it runs after they are validated, with whatever is available.
"""

from __future__ import annotations

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.core.config import Settings

from .nodes import SupervisorNodes
from .registry import AgentRegistry
from .state import ResearchState, SupervisorSettings

logger = structlog.get_logger("app.supervisor")

# Safety net only: the retry limits bound the loops. The longest legal run is
# 8 + 3 * SUPERVISOR_MAX_RETRIES steps (23 at the maximum setting of 5).
RECURSION_LIMIT = 25
ANALYSIS_NODES = ["fundamental_analysis", "technical_analysis", "news_analysis"]


def build_workflow(
    registry: AgentRegistry, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    n = SupervisorNodes(registry)
    b = StateGraph(ResearchState)
    for name in (
        "understand_request",
        *ANALYSIS_NODES,
        "validate_results",
        "retry_failed_agents",
        "mark_unavailable",
        "risk_analysis",
        "identify_conflicts",
        "prepare_consolidated_output",
        "generate_report",
    ):
        b.add_node(name, getattr(n, name))
    b.add_edge(START, "understand_request")
    b.add_conditional_edges("understand_request", n.route_after_request, [*ANALYSIS_NODES, END])
    b.add_edge(ANALYSIS_NODES, "validate_results")  # join: waits for all three
    b.add_conditional_edges(
        "validate_results",
        n.route_after_validation,
        ["retry_failed_agents", "mark_unavailable", "risk_analysis"],
    )
    b.add_edge("retry_failed_agents", "validate_results")
    b.add_edge("mark_unavailable", "risk_analysis")
    b.add_conditional_edges(
        "risk_analysis", n.route_after_risk, ["risk_analysis", "identify_conflicts"]
    )
    b.add_edge("identify_conflicts", "prepare_consolidated_output")
    b.add_conditional_edges(
        "prepare_consolidated_output", n.route_after_consolidation, ["generate_report", END]
    )
    b.add_edge("generate_report", END)
    return b.compile(checkpointer=checkpointer)


def run_config(task_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": task_id}, "recursion_limit": RECURSION_LIMIT}


@asynccontextmanager
async def open_checkpointer(
    settings: Settings, task_id: str
) -> AsyncIterator[BaseCheckpointSaver[Any] | None]:
    """SUPERVISOR_CHECKPOINTER: memory (default), postgres, or none.

    Checkpoints are deleted when the run ends: the result is stored on the user's task, and a
    copy left here would survive the user deleting that task."""
    kind = settings.SUPERVISOR_CHECKPOINTER
    if kind == "none":
        yield None
        return
    if kind == "postgres":
        try:
            from langgraph.checkpoint.postgres.aio import (  # type: ignore[import-not-found]
                AsyncPostgresSaver,
            )
        except ImportError:
            logger.warning("postgres_checkpointer_not_installed_using_memory")
        else:
            dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://", 1)
            async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
                await saver.setup()
                try:
                    yield saver
                finally:
                    await saver.adelete_thread(task_id)
            return
    yield MemorySaver()  # one per run, released with it


def mermaid() -> str:
    async def unused(*_: Any) -> Any:
        raise RuntimeError("diagram only")

    registry = AgentRegistry(unused, unused, unused, unused, unused, unused, SupervisorSettings())
    return build_workflow(registry).get_graph().draw_mermaid()


def main() -> None:
    parser = argparse.ArgumentParser(description="Supervisor workflow tools")
    parser.add_argument("--mermaid", action="store_true", help="print the graph as Mermaid")
    if parser.parse_args().mermaid:
        print(mermaid())
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
