"""Run each agent ON ITS OWN through its runner, with real provider data (no mocks).

    python -m scripts.check_agents                       # INFY on NSE, period 1Y
    python -m scripts.check_agents --ticker AAPL --market NASDAQ --period 6M

Needs the development database (make migrate; listings loaded) and network access to the data
providers. Prints status, number of metrics, findings and data gaps, and duration per agent.
Risk runs twice: alone (all upstream outputs unavailable) and with the three outputs above.
Exit code 1 if any agent raised or returned status "failed".
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections.abc import Awaitable, Callable
from typing import Any, get_args

from app.agents.common.runtime import default_runner_deps
from app.agents.common.schemas import AgentOutputBase, AgentRequest, AnalysisPeriod, UpstreamOutputs
from app.agents.fundamental.runner import run_fundamental_agent
from app.agents.news_sentiment.runner import run_news_agent
from app.agents.risk.runner import run_risk_agent
from app.agents.technical.runner import run_technical_agent
from app.core.logging import configure_logging


def _row(name: str, out: AgentOutputBase | None, seconds: float, error: str | None) -> list[str]:
    if out is None:
        return [name, "ERROR", "-", "-", "-", f"{seconds:.1f} s", error or ""]
    gaps = "; ".join(g.field for g in out.data_gaps) or "none"
    return [
        name,
        out.status,
        str(len(out.metrics)),
        str(len(out.findings)),
        f"{len(out.data_gaps)} ({gaps})",
        f"{seconds:.1f} s",
        out.error or "",
    ]


async def _timed(
    fn: Callable[[], Awaitable[Any]],
) -> tuple[AgentOutputBase | None, float, str | None]:
    start = time.perf_counter()
    try:
        out = await fn()
        return out, time.perf_counter() - start, None
    except Exception as exc:  # report, keep checking the other agents
        return None, time.perf_counter() - start, f"{type(exc).__name__}: {exc}"


async def main(ticker: str, market: str, period: str) -> int:
    configure_logging()
    deps = default_runner_deps()
    req = AgentRequest(
        company_name=ticker,
        ticker=ticker,
        market=market,  # type: ignore[arg-type]
        analysis_period=period,  # type: ignore[arg-type]
        user_id="check-agents-script",
    )
    rows: list[list[str]] = []
    fund, s, e = await _timed(lambda: run_fundamental_agent(req, deps=deps))
    rows.append(_row("fundamental", fund, s, e))
    tech, s, e = await _timed(lambda: run_technical_agent(req, deps=deps))
    rows.append(_row("technical", tech, s, e))
    news, s, e = await _timed(lambda: run_news_agent(req, deps=deps))
    rows.append(_row("news", news, s, e))
    risk_alone, s, e = await _timed(lambda: run_risk_agent(req, UpstreamOutputs(), deps=deps))
    rows.append(_row("risk (no upstream)", risk_alone, s, e))
    upstream = UpstreamOutputs(fundamental=fund, technical=tech, news=news)  # type: ignore[arg-type]
    risk_full, s, e = await _timed(lambda: run_risk_agent(req, upstream, deps=deps))
    rows.append(_row("risk (with upstream)", risk_full, s, e))

    header = ["agent", "status", "metrics", "findings", "data_gaps", "duration", "error"]
    print(f"\nAgent check: {ticker} on {market}, period {period}\n")
    print("| " + " | ".join(header) + " |")
    print("|" + "---|" * len(header))
    for r in rows:
        print("| " + " | ".join(c.replace("|", "/") for c in r) + " |")
    from app.db.session import get_engine

    await get_engine().dispose()
    bad = [r[0] for r in rows if r[1] in ("ERROR", "failed")]
    if bad:
        print(f"\nFAILED: {', '.join(bad)}")
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ticker", default="INFY")
    parser.add_argument("--market", default="NSE", choices=["NSE", "BSE", "NYSE", "NASDAQ"])
    parser.add_argument("--period", default="1Y", choices=list(get_args(AnalysisPeriod)))
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.ticker, args.market, args.period)))
