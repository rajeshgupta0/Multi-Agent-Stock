"""Assert that one research run is fully stored in PostgreSQL (used by e2e/workflow.spec.ts).

python -m scripts.check_stored_run <task_id> <currency>      with DATABASE_URL set
"""

from __future__ import annotations

import asyncio
import sys
import uuid

from sqlalchemy import func, select

from app.db.session import get_sessionmaker
from app.models.user_data import AgentResult, ResearchReport, ResearchTask, SourceDocument
from app.supervisor.consolidate import ConsolidatedResearch


async def main(task_id: uuid.UUID, currency: str) -> int:
    async with get_sessionmaker()() as db:
        task = await db.get(ResearchTask, task_id)
        if task is None or task.supervisor_output is None:
            print("research_tasks: no finished row")
            return 1
        doc = ConsolidatedResearch.model_validate(task.supervisor_output)
        agents = (
            await db.execute(
                select(AgentResult.agent_name, AgentResult.status).where(
                    AgentResult.task_id == task_id
                )
            )
        ).all()
        sources = await db.scalar(
            select(func.count()).where(
                SourceDocument.task_id == task_id, SourceDocument.retrieved_at.is_not(None)
            )
        )
        report = (
            await db.scalars(select(ResearchReport).where(ResearchReport.task_id == task_id))
        ).first()
    checks = {
        f"research_tasks: {task.status}": task.status in ("completed", "partial"),
        f"currency: {doc.currency}": doc.currency == currency,
        f"agent_results: {len({a.agent_name for a in agents})} agents": len(
            {a.agent_name for a in agents}
        )
        == 4,
        f"source_documents: {sources} rows": bool(sources),
        f"research_reports: {report.status if report else 'none'}": report is not None
        and report.pdf is not None
        and bool(report.markdown)
        and report.report_json is not None,
    }
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(uuid.UUID(sys.argv[1]), sys.argv[2])))
