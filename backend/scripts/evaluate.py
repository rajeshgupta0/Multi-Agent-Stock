"""Measure the eight evaluation metrics of the Module 10 document and write
docs/evaluation-report.md.

    python -m scripts.evaluate                       five new runs with live data, two at a time
    python -m scripts.evaluate --reuse               the newest finished run of each company
    python -m scripts.evaluate INFY:NSE AAPL:NASDAQ  other companies

Nothing is rounded up and failures are listed. Fault injection runs the supervisor scenario tests
(fake failing agents) against the test database.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import tempfile
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree  # reads only the junit file pytest just wrote

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.llm.client import get_llm_client
from app.models.user_data import ResearchReport, ResearchTask
from app.reports.models import ResearchReportDoc
from app.reports.support_check import SupportResult, check_support, sample_facts
from app.services.evaluation import EvaluationMetrics, Ratio, Timing, compute
from app.services.link_check import check_task_links
from scripts import verify_calculations, verify_risk
from scripts.research_runs import Sessions, latest_finished, parse_company, run_company

BACKEND = Path(__file__).resolve().parents[1]
OUT = BACKEND.parent / "docs" / "evaluation-report.md"
COMPANIES = ["INFY:NSE", "TCS:NSE", "RELIANCE:NSE", "AAPL:NASDAQ", "MSFT:NASDAQ"]
PARALLEL_RUNS = 2  # polite to the free data providers

# Scenario test -> what is injected and what must happen
SCENARIOS = {
    "test_news_fails_once_then_succeeds": "News times out once: retried, run completes",
    "test_news_fails_repeatedly": "News stays down: marked unavailable, run is partial",
    "test_empty_output_is_detected_and_retried_at_most_once": "Empty output: retried once, then unavailable",
    "test_invalid_structure_is_rejected_and_never_stored_as_completed": "Invalid output: rejected, never stored as completed",
    "test_one_agent_without_data_is_not_retried": "Provider has no data: no retry, the others continue",
    "test_risk_agent_is_retried_on_its_own": "Risk fails once: only Risk is retried",
    "test_failed_agents_leave_nulls_and_no_invented_values": "Failed agents: results stay empty, nothing invented",
}


@dataclass
class CompanyResult:
    name: str
    task_id: uuid.UUID | None
    status: str
    metrics: EvaluationMetrics | None
    sections: list[str]  # what is not complete, and why
    links: dict[str, str]
    warnings: list[str]


def pct(value: float | None, digits: int = 1) -> str:
    return "not measured" if value is None else f"{value * 100:.{digits}f}%"


def share(r: Ratio) -> str:
    return f"{pct(r.value)} ({r.part} of {r.total})"


def secs(t: Timing) -> str:
    if t.median_seconds is None:
        return "not measured | not measured"
    return f"{t.median_seconds:.2f} s | {t.p90_seconds:.2f} s"


async def fault_injection() -> dict[str, bool]:
    """Scenario -> passed, read from the junit file of a pytest run."""
    path = "tests/integration/test_supervisor_workflow.py"
    env = os.environ.copy()
    env.setdefault(
        "TEST_DATABASE_URL",
        "postgresql+asyncpg://stocksage:stocksage@localhost:5432/stocksage_eval_test",
    )
    with tempfile.TemporaryDirectory() as tmp:
        junit = Path(tmp) / "junit.xml"
        cmd = [sys.executable, "-m", "pytest", "-q", f"--junitxml={junit}"]
        await asyncio.to_thread(
            subprocess.run,
            cmd + [f"{path}::{name}" for name in SCENARIOS],
            cwd=BACKEND,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        cases = ElementTree.parse(junit).iter("testcase") if junit.exists() else []  # noqa: S314
        passed = {
            str(c.get("name")): c.find("failure") is None and c.find("error") is None for c in cases
        }
    return {name: passed.get(name, False) for name in SCENARIOS}


async def newest_report(sessions: Sessions, task_id: uuid.UUID) -> ResearchReportDoc | None:
    async with sessions() as db:
        body = await db.scalar(
            select(ResearchReport.report_json)
            .where(ResearchReport.task_id == task_id, ResearchReport.report_json.is_not(None))
            .order_by(ResearchReport.version.desc())
            .limit(1)
        )
    return ResearchReportDoc.model_validate(body) if body else None


async def evaluate_company(
    sessions: Sessions, text: str, period: str, reuse: bool, gate: asyncio.Semaphore
) -> CompanyResult:
    ticker, market = parse_company(text)
    task: ResearchTask | None
    async with gate:
        if reuse:
            async with sessions() as db:
                task = await latest_finished(db, ticker, market, period)
            task_id = task.task_id if task else None
        else:
            task_id = await run_company(sessions, ticker, market, period)
    name = f"{ticker} ({market})"
    if task_id is None:
        return CompanyResult(name, None, "no finished run", None, [], {}, [])
    async with sessions() as db:
        links = await check_task_links(db, task_id)
    async with sessions() as db:
        task = await db.get(ResearchTask, task_id)
        metrics = await compute(db, get_settings(), [task_id])
    if task is None:
        raise SystemExit(f"task {task_id} disappeared during the evaluation")
    doc = await newest_report(sessions, task_id)
    incomplete = [
        f"{s.title}: {s.status}, {s.unavailable_reason}"
        for s in (doc.sections if doc else [])
        if s.status != "complete"
    ]
    warnings = list((task.progress or {}).get("warnings") or [])
    return CompanyResult(name, task_id, task.status, metrics, incomplete, links, warnings)


def render(
    results: Sequence[CompanyResult],
    total: EvaluationMetrics,
    checks: tuple[int, int],
    support: SupportResult,
    faults: dict[str, bool],
    period: str,
) -> str:
    good = sum(faults.values())
    done = [r for r in results if r.metrics]
    out = [
        "# Evaluation report",
        "",
        f"Generated by `python -m scripts.evaluate` on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC.",
        "",
        "## Method",
        "",
        f"- {len(done)} research runs with live provider data, analysis period {period}: "
        + ", ".join(r.name for r in done)
        + ".",
        "- The runs use the same service as the web app, started directly instead of through HTTP.",
        "- An agent counts as completed when its output passed validation. Such an output can still "
        "have gaps, which it states.",
        "- Five runs are a small sample: the percentages describe these runs, not the system in "
        "general.",
        "",
        "## The eight metrics",
        "",
        "| # | Metric | Result | How it is measured |",
        "| --- | --- | --- | --- |",
        f"| 1 | Calculation accuracy | {share(Ratio(part=checks[0], total=checks[1], value=checks[0] / checks[1]))} "
        "| `verify_calculations` and `verify_risk`: stored real INFY and AAPL data, recomputed with "
        "plain Python loops |",
        f"| 2 | Citation coverage | {pct(total.citation_coverage)} "
        "| Fact and calculated statements that cite a listed source, mean per report |",
        f"| 3a | Citation correctness: links that open | {share(total.links_open)} "
        f"| One request per source link. {total.links_blocked} more links refuse automated requests "
        "and are not counted |",
        f"| 3b | Citation correctness: source supports statement | {pct(support.supported_share)} "
        f"| {support.sampled} statements sampled. {support.note} |",
        f"| 4 | Agent completion rate | {share(total.agent_completion)} | Last attempt of each agent |",
        f"| 5 | Error recovery | {pct(good / len(faults))} ({good} of {len(faults)}) "
        "| Injected failures that end in the correct state with no invented data |",
        f"| 6 | Response time per task, median and 90th percentile | {secs(total.task_timing).replace(' | ', ' and ')} "
        "| Stored start and finish times, including the report |",
        "| 7 | Operational cost per task | "
        + (
            "not measured"
            if total.cost.cost_usd_per_task is None
            else f"${total.cost.cost_usd_per_task:.4f}"
        )
        + f" | {total.cost.note} Tokens per task: {total.cost.tokens_per_task}. No paid data API is configured |",
        f"| 8 | Report completeness | {pct(total.report_completeness)} | Complete sections divided by 7, mean per report |",
        "",
        "## Agents",
        "",
        "| Agent | Completed | Median time | 90th percentile |",
        "| --- | --- | --- | --- |",
        *(f"| {a.agent} | {share(a.completion)} | {secs(a.timing)} |" for a in total.agents),
        "",
        "## Results per company",
        "",
        "| Company | Status | Agents | Time | Citation coverage | Completeness | Links open |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        m = r.metrics
        if m is None:
            out.append(f"| {r.name} | {r.status} | - | - | - | - | - |")
            continue
        seconds = m.task_timing.median_seconds
        out.append(
            f"| {r.name} | {r.status} | {m.agent_completion.part} of {m.agent_completion.total} "
            f"| {f'{seconds:.1f} s' if seconds is not None else '-'} "
            f"| {pct(m.citation_coverage)} | {pct(m.report_completeness)} | {share(m.links_open)} |"
        )
    out += ["", "## Error recovery scenarios", "", "| Injected failure | Result |", "| --- | --- |"]
    out += [f"| {SCENARIOS[n]} | {'PASS' if ok else 'FAIL'} |" for n, ok in faults.items()]
    out += ["", "## Failures and gaps seen", ""]
    seen: list[str] = []
    for r in results:
        for s in r.sections:
            seen.append(f"- **{r.name}**: {s}.")
        seen += [f"- **{r.name}**, warning: {w}" for w in r.warnings]
        for url, status in sorted(r.links.items()):
            if status != "ok":
                seen.append(f"- **{r.name}**, link {status}: <{url}>")
    out += seen or ["- None in these runs."]
    out += ["", "## Areas for improvement", "", *improvements(results, total, support), ""]
    out.append("For research and educational purposes only. Not investment advice.")
    return "\n".join(out) + "\n"


def improvements(
    results: Sequence[CompanyResult], total: EvaluationMetrics, support: SupportResult
) -> list[str]:
    """Only points that follow from this run's results."""
    lines = []
    gaps = Counter(s.split(":")[0] for r in results for s in r.sections)
    for title, n in gaps.most_common():
        lines.append(
            f"- **{title}** was incomplete in {n} of {len(results)} reports (reasons above)."
        )
    if support.supported_share is None:
        lines.append(f"- **Support check**: no result. {support.note}")
    if total.cost.input_tokens == 0:
        lines.append(
            "- **AI-written text**: these runs used the fixed templates, so its quality, speed and "
            "cost are not measured."
        )
    if total.links_blocked:
        lines.append(
            f"- **Links**: {total.links_blocked} sites refuse automated requests; those need a "
            "manual check."
        )
    slow = max(total.agents, key=lambda a: a.timing.p90_seconds or 0, default=None)
    if slow and slow.timing.p90_seconds:
        lines.append(
            f"- **Speed**: {slow.agent} is the slowest agent (90th percentile "
            f"{slow.timing.p90_seconds:.1f} s)."
        )
    lines.append("- **Sample size**: more companies and repeated runs would give firmer numbers.")
    return lines


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("companies", nargs="*", default=COMPANIES)
    parser.add_argument("--period", default="1Y")
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()
    sessions = get_sessionmaker()
    gate = asyncio.Semaphore(PARALLEL_RUNS)
    faults_job = asyncio.create_task(fault_injection())
    results = await asyncio.gather(
        *(evaluate_company(sessions, c, args.period, args.reuse, gate) for c in args.companies)
    )
    ids = [r.task_id for r in results if r.task_id]
    async with sessions() as db:
        total = await compute(db, get_settings(), ids)
    pairs: list[tuple[str, str]] = []
    for task_id in ids:
        doc = await newest_report(sessions, task_id)
        pairs += sample_facts(doc) if doc else []
    support = await check_support(pairs[:20], get_llm_client())
    rows, _ = await verify_calculations.verify()
    risk_rows, _ = await verify_risk.verify()
    passed = [r.passed for r in rows] + [r.passed for r in risk_rows]
    checks = (sum(passed), len(passed))
    text = render(results, total, checks, support, await faults_job, args.period)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
