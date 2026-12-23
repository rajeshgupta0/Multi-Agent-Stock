"""Write the PDF and Markdown of real research runs to docs/sample-reports/.

    python -m scripts.sample_reports [INFY:NSE AAPL:NASDAQ] [--period 1Y] [--reuse]

Uses live provider data. --reuse takes the newest finished evaluation run instead of a new one.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.models.user_data import ResearchReport
from app.reports.models import ResearchReportDoc
from scripts.research_runs import latest_finished, parse_company, run_company

OUT = Path(__file__).resolve().parents[2] / "docs" / "sample-reports"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("companies", nargs="*", default=["INFY:NSE", "AAPL:NASDAQ"])
    parser.add_argument("--period", default="1Y")
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sessions = get_sessionmaker()
    for ticker, market in map(parse_company, args.companies):
        if not args.reuse:
            await run_company(sessions, ticker, market, args.period)
        async with sessions() as db:
            task = await latest_finished(db, ticker, market, args.period)
            row = None
            if task is not None:
                newest = (
                    select(ResearchReport)
                    .where(ResearchReport.task_id == task.task_id)
                    .order_by(ResearchReport.version.desc())
                    .limit(1)
                )
                row = (await db.execute(newest)).scalar_one_or_none()
            if task is None or row is None or row.report_json is None:
                print(f"{ticker}: no report ({task.error if task else 'no finished run'})")
                continue
            doc = ResearchReportDoc.model_validate(row.report_json)
            stem = f"{ticker}_{market}_{row.generated_at:%Y-%m-%d}_report"
            for old in OUT.glob(f"{ticker}_{market}_*_report.*"):
                old.unlink()  # one sample per company
            (OUT / f"{stem}.md").write_text(row.markdown or "", encoding="utf-8", newline="\n")
            if row.pdf:
                (OUT / f"{stem}.pdf").write_bytes(row.pdf)
            print(
                f"\n{doc.title}: task {task.status}, report {row.status}, "
                f"PDF {len(row.pdf or b'') // 1024} KB"
            )
            for s in doc.sections:
                print(f"  {s.title:<32} {s.status:<12} {s.unavailable_reason or ''}")
            print(f"  completeness {doc.completeness:.1%}, coverage {doc.citation_coverage:.1%}")


if __name__ == "__main__":
    asyncio.run(main())
