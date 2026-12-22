"""Verify the Risk agent's historical volatility and maximum drawdown (Module 6).

Uses the labelled REAL INFY (NSE) bars stored in tests/fixtures/verification/NSE_INFY/
(yfinance, captured once by scripts/capture_verification_fixtures.py; provenance in meta.json).

1. Runs the Risk agent on those bars (same price basis as the agent: adjusted close when every
   bar has one, otherwise close).
2. Recomputes every figure independently with plain Python loops (no pandas, no numpy):
   daily log and simple returns, sample std (ddof=1), annualised HV = std x sqrt(252) x 100,
   rolling 20-/60-day HV, running peak, drawdown, MDD % = (trough - peak) / peak x 100, peak /
   trough / recovery dates, current drawdown and the downside-risk level.
3. Compares within 1e-9 (dates and labels must match exactly), prints a pass/fail table and
   writes it to docs/verification-report.md as the "Risk agent" section.

Run: cd backend && python -m scripts.verify_risk
"""

from __future__ import annotations

import asyncio
import math
import sys
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.agents.common.schemas import SecurityRef
from app.agents.risk.agent import RiskAgent
from app.agents.risk.schemas import RiskBar, RiskConfig, RiskInput
from app.core.markets import Exchange
from scripts.verify_calculations import FIXTURES, REPORT, RISK_MARKER, load

TOLERANCE = 1e-9
TRADING_DAYS = 252


# ------------------------------------------------------------------ reference (plain loops)


def sample_std(xs: list[float]) -> float:
    mean = 0.0
    for x in xs:
        mean += x
    mean /= len(xs)
    acc = 0.0
    for x in xs:
        acc += (x - mean) * (x - mean)
    return math.sqrt(acc / (len(xs) - 1))


def log_returns(values: list[float]) -> list[float]:
    out = []
    for i in range(1, len(values)):
        out.append(math.log(values[i] / values[i - 1]))
    return out


def simple_returns(values: list[float]) -> list[float]:
    out = []
    for i in range(1, len(values)):
        out.append(values[i] / values[i - 1] - 1)
    return out


def rolling_last(values: list[float], window: int) -> float:
    rets = log_returns(values)
    return sample_std(rets[-window:]) * math.sqrt(TRADING_DAYS) * 100


@dataclass
class RefDrawdown:
    mdd_pct: float
    peak_date: date
    peak_price: float
    trough_date: date
    trough_price: float
    recovery_date: date | None
    current_pct: float


def drawdown(dates: list[date], values: list[float]) -> RefDrawdown:
    peak, peak_i = values[0], 0
    worst, worst_peak_i, worst_trough_i = 0.0, 0, 0
    for i, v in enumerate(values):
        if v > peak:
            peak, peak_i = v, i
        dd = (v - peak) / peak
        if dd < worst:
            worst, worst_peak_i, worst_trough_i = dd, peak_i, i
    peak_price = values[worst_peak_i]
    recovery: date | None = None
    for j in range(worst_trough_i + 1, len(values)):
        if values[j] >= peak_price:
            recovery = dates[j]
            break
    high = values[0]
    for v in values:
        high = max(high, v)
    return RefDrawdown(
        mdd_pct=(values[worst_trough_i] - peak_price) / peak_price * 100,
        peak_date=dates[worst_peak_i],
        peak_price=peak_price,
        trough_date=dates[worst_trough_i],
        trough_price=values[worst_trough_i],
        recovery_date=recovery,
        current_pct=(values[-1] - high) / high * 100,
    )


def downside_level(mdd: float, cfg: RiskConfig) -> str:
    if mdd < cfg.mdd_high_pct:
        return "high"
    if mdd < cfg.mdd_moderate_pct:
        return "moderate"
    return "low"


# ------------------------------------------------------------------ comparison


@dataclass
class Row:
    metric: str
    agent: Any
    reference: Any
    diff: float | None
    passed: bool


def num_row(metric: str, agent: float | None, ref: float) -> Row:
    if agent is None:
        return Row(metric, None, ref, None, False)
    d = abs(agent - ref)
    return Row(metric, agent, ref, d, d <= TOLERANCE)


def exact_row(metric: str, agent: Any, ref: Any) -> Row:
    return Row(metric, agent, ref, None, agent == ref)


async def verify() -> tuple[list[Row], dict[str, Any]]:
    fx = load(FIXTURES / "NSE_INFY")
    sec = SecurityRef(symbol="INFY", exchange=Exchange.NSE, currency=fx.meta["currency"])
    cfg = RiskConfig()
    out = await RiskAgent(None).run(
        RiskInput(
            security=sec,
            analysis_period="1Y",
            company_name="Infosys Limited",
            currency=sec.currency,
            bars=[
                RiskBar(date=d, close=c, adj_close=a)
                for d, c, a in zip(fx.dates, fx.close, fx.adj_close, strict=True)
            ],
            as_of=fx.dates[-1],
            config=cfg,
        )
    )
    use_adj = all(a is not None for a in fx.adj_close)
    values = [float(a) for a in fx.adj_close] if use_adj else list(fx.close)  # type: ignore[arg-type]
    hv, md = out.historical_volatility, out.maximum_drawdown
    if hv is None or md is None:
        raise SystemExit("risk agent returned no volatility/drawdown section")

    lr = log_returns(values)
    daily_log = sample_std(lr)
    daily_simple = sample_std(simple_returns(values))
    ref_dd = drawdown(fx.dates, values)
    rows = [
        exact_row("n_returns", hv.n_returns, len(lr)),
        exact_row("period_start", hv.period_start, fx.dates[0]),
        exact_row("period_end", hv.period_end, fx.dates[-1]),
        num_row("daily_std (log returns)", hv.daily_std, daily_log),
        num_row(
            "annualised_hv % (log returns)",
            hv.annualised_hv,
            daily_log * math.sqrt(TRADING_DAYS) * 100,
        ),
        num_row("daily_std (simple returns)", hv.daily_std_simple, daily_simple),
        num_row(
            "annualised_hv % (simple returns)",
            hv.annualised_hv_simple,
            daily_simple * math.sqrt(TRADING_DAYS) * 100,
        ),
        num_row("rolling_20d HV %", hv.rolling_20d, rolling_last(values, 20)),
        num_row("rolling_60d HV %", hv.rolling_60d, rolling_last(values, 60)),
        num_row("max_drawdown_pct", md.max_drawdown_pct, ref_dd.mdd_pct),
        exact_row("peak_date", md.peak_date, ref_dd.peak_date),
        num_row("peak_price", md.peak_price, ref_dd.peak_price),
        exact_row("trough_date", md.trough_date, ref_dd.trough_date),
        num_row("trough_price", md.trough_price, ref_dd.trough_price),
        exact_row("recovery_date", md.recovery_date, ref_dd.recovery_date),
        num_row("current_drawdown_pct", md.current_drawdown_pct, ref_dd.current_pct),
        exact_row(
            "downside_risk_level", md.downside_risk_level, downside_level(ref_dd.mdd_pct, cfg)
        ),
    ]
    info = {
        "basis": "adjusted close" if use_adj else "close",
        "bars": len(values),
        "start": fx.dates[0],
        "end": fx.dates[-1],
        "source": fx.meta["source"],
        "retrieved_at": fx.meta["retrieved_at"]["prices"],
        "recovery_status": md.recovery_status,
    }
    return rows, info


def fmt(v: Any) -> str:
    if v is None:
        return "None"
    if isinstance(v, float):
        return f"{v:.12g}"
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def table(rows: list[Row]) -> str:
    lines = [
        "| metric | agent value | reference value | abs diff | result |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        diff = f"{r.diff:.3e}" if r.diff is not None else "exact match" if r.passed else "-"
        lines.append(
            f"| {r.metric} | {fmt(r.agent)} | {fmt(r.reference)} | {diff} | "
            f"{'pass' if r.passed else 'FAIL'} |"
        )
    return "\n".join(lines)


def section(rows: list[Row], info: dict[str, Any]) -> str:
    passed = sum(r.passed for r in rows)
    return (
        f"{RISK_MARKER}\n"
        "## Risk agent (Module 6): historical volatility and maximum drawdown\n\n"
        f"Dataset: NSE:INFY, {info['bars']} daily bars {info['start'].isoformat()} to "
        f"{info['end'].isoformat()}, basis **{info['basis']}**, source {info['source']} "
        f"(retrieved {info['retrieved_at']}); labelled real-data fixture "
        "`backend/tests/fixtures/verification/NSE_INFY/`.\n\n"
        "Reference values are recomputed with plain Python loops (no pandas, no numpy) in "
        f"`backend/scripts/verify_risk.py`. Tolerance: {TOLERANCE:g} for numbers; dates and "
        f"labels must match exactly. Drawdown recovery status: {info['recovery_status']}.\n\n"
        f"**{passed}/{len(rows)} checks pass.**\n\n" + table(rows) + "\n"
    )


def main() -> int:
    rows, info = asyncio.run(verify())
    print(table(rows))
    old = REPORT.read_text(encoding="utf-8") if REPORT.exists() else ""
    head = old[: old.index(RISK_MARKER)] if RISK_MARKER in old else old
    REPORT.write_text(head.rstrip() + "\n\n" + section(rows, info), encoding="utf-8")
    failed = [r for r in rows if not r.passed]
    print(f"\n{len(rows) - len(failed)}/{len(rows)} checks pass -> {REPORT}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
