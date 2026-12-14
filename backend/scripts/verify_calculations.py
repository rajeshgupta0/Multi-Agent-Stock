"""Independent verification of the agents' calculations on real stored data.

For each labelled fixture in tests/fixtures/verification/ (INFY on NSE and AAPL on Nasdaq,
captured once by scripts/capture_verification_fixtures.py) this script:

1. runs the real Technical, Risk and Fundamental agents (no LLM) on that data, exactly as
   the app would after Module 2 has stored it;
2. recomputes SMA, EMA, RSI, MACD, historical volatility, maximum drawdown, P/E, P/B and ROE
   from the raw fixture files with plain Python loops (no pandas, no numpy, no rolling
   windows), using the formulas in docs/calculations.md;
3. compares the two within a tolerance and writes docs/verification-report.md.

    python -m scripts.verify_calculations          # writes the report, exit 1 on any FAIL

A metric the source data cannot support (for example P/E when the provider returns no
diluted EPS, or P/B when statement and price currencies differ) must be unavailable in BOTH
the agent and the reference; that counts as a pass and the reason is shown.
"""

from __future__ import annotations

import asyncio
import csv
import json
import math
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from app.agents.common.schemas import SecurityRef
from app.agents.fundamental.agent import FundamentalAgent
from app.agents.fundamental.schemas import (
    FundamentalInput,
    LatestPrice,
    ProfileData,
    StatementPeriodData,
    StatementSet,
)
from app.agents.risk.agent import RiskAgent
from app.agents.risk.schemas import RiskBar, RiskInput
from app.agents.technical.agent import TechnicalAgent
from app.agents.technical.schemas import Bar, TechnicalInput
from app.core.markets import Exchange
from app.services.statements import normalise_statement

BACKEND = Path(__file__).resolve().parents[1]
FIXTURES = BACKEND / "tests" / "fixtures" / "verification"
REPORT = BACKEND.parent / "docs" / "verification-report.md"
ABS_TOL = 1e-4  # agents round to 6 decimals; this leaves room only for float noise
TRADING_DAYS = 252

# Line items as the app maps them for yfinance (docs/data-sources.md): first label present wins.
NET_INCOME_LABELS = ("Net Income", "Net Income Common Stockholders")
EQUITY_LABELS = ("Total Equity Gross Minority Interest", "Stockholders Equity")
EPS_LABELS = ("Diluted EPS",)


# ------------------------------------------------------------------ fixture loading


@dataclass
class Fixture:
    key: str
    meta: dict[str, Any]
    dates: list[date]
    close: list[float]
    adj_close: list[float | None]
    rows: list[dict[str, str]]
    statements: dict[str, dict[str, Any]]  # name -> {"currency", "frame": split json}
    profile: dict[str, Any]


def load(folder: Path) -> Fixture:
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    rows: list[dict[str, str]] = []
    with (folder / "prices.csv").open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["close"] and float(row["close"]) > 0:
                rows.append(row)
    statements = {
        name: json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("income_annual", "income_quarterly", "balance_annual")
    }
    return Fixture(
        key=f"{meta['exchange']}:{meta['symbol']}",
        meta=meta,
        dates=[date.fromisoformat(r["trade_date"]) for r in rows],
        close=[float(r["close"]) for r in rows],
        adj_close=[float(r["adj_close"]) if r.get("adj_close") else None for r in rows],
        rows=rows,
        statements=statements,
        profile=json.loads((folder / "profile.json").read_text(encoding="utf-8")),
    )


# ------------------------------------------------------------------ reference (plain loops)


def ref_sma(values: list[float], n: int) -> float | None:
    if len(values) < n:
        return None
    total = 0.0
    for v in values[len(values) - n :]:
        total += v
    return total / n


def ref_ema_series(values: list[float], n: int) -> list[float | None]:
    """Seed: mean of the first n values at index n-1; then alpha = 2/(n+1)."""
    out: list[float | None] = [None] * len(values)
    if len(values) < n:
        return out
    seed = 0.0
    for v in values[:n]:
        seed += v
    prev = seed / n
    out[n - 1] = prev
    alpha = 2.0 / (n + 1)
    for i in range(n, len(values)):
        prev = alpha * values[i] + (1 - alpha) * prev
        out[i] = prev
    return out


def ref_rsi(values: list[float], n: int = 14) -> float | None:
    """Wilder: first averages are simple means of the first n gains/losses, then
    avg = (avg_prev * (n-1) + x) / n."""
    if len(values) < n + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(values)):
        change = values[i] - values[i - 1]
        gains.append(change if change > 0 else 0.0)
        losses.append(-change if change < 0 else 0.0)
    avg_gain = sum(gains[:n]) / n
    avg_loss = sum(losses[:n]) / n
    for i in range(n, len(gains)):
        avg_gain = (avg_gain * (n - 1) + gains[i]) / n
        avg_loss = (avg_loss * (n - 1) + losses[i]) / n
    if avg_loss == 0:
        return 50.0 if avg_gain == 0 else 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def ref_macd(values: list[float]) -> tuple[float, float, float] | None:
    fast, slow = ref_ema_series(values, 12), ref_ema_series(values, 26)
    line: list[float] = []
    for f, s in zip(fast, slow, strict=True):
        if f is not None and s is not None:
            line.append(f - s)
    signal = ref_ema_series(line, 9)
    if not line or signal[-1] is None:
        return None
    last_signal = signal[-1]
    return line[-1], last_signal, line[-1] - last_signal


def _sample_std(xs: list[float]) -> float:
    mean = sum(xs) / len(xs)
    acc = 0.0
    for x in xs:
        acc += (x - mean) ** 2
    return math.sqrt(acc / (len(xs) - 1))


def ref_volatility(values: list[float], window: int | None) -> float | None:
    """Annualised % std (ddof=1) of daily log returns: the last `window` returns, or all."""
    rets = [math.log(values[i] / values[i - 1]) for i in range(1, len(values))]
    if window is not None:
        if len(rets) < window:
            return None
        rets = rets[-window:]
    if len(rets) < 2:
        return None
    return _sample_std(rets) * math.sqrt(TRADING_DAYS) * 100


def ref_max_drawdown(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    peak = values[0]
    worst = 0.0
    for v in values:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return worst * 100


def _frame_item(doc: dict[str, Any], labels: tuple[str, ...], column: int) -> float | None:
    frame = doc["frame"]
    for label in labels:
        if label in frame["index"]:
            raw = frame["data"][frame["index"].index(label)][column]
            if raw is not None and not (isinstance(raw, float) and math.isnan(raw)):
                return float(raw)
    return None


def _column(doc: dict[str, Any], period_end: str) -> int | None:
    cols = list(doc["frame"]["columns"])
    return cols.index(period_end) if period_end in cols else None


@dataclass
class RefValue:
    value: float | None
    reason: str | None = None


def ref_roe(fx: Fixture) -> RefValue:
    inc, bal = fx.statements["income_annual"], fx.statements["balance_annual"]
    cols = sorted(inc["frame"]["columns"], reverse=True)
    for end in cols:  # newest annual period that has net income
        ni = _frame_item(inc, NET_INCOME_LABELS, inc["frame"]["columns"].index(end))
        if ni is None:
            continue
        b = _column(bal, end)
        if b is None:
            return RefValue(None, "no balance sheet for the same fiscal year")
        closing = _frame_item(bal, EQUITY_LABELS, b)
        bal_cols = sorted(bal["frame"]["columns"], reverse=True)
        prev = (
            bal_cols[bal_cols.index(end) + 1] if bal_cols.index(end) + 1 < len(bal_cols) else None
        )
        opening = _frame_item(bal, EQUITY_LABELS, _column(bal, prev)) if prev else None  # type: ignore[arg-type]
        if closing is None:
            return RefValue(None, "equity not available")
        base = (opening + closing) / 2 if opening is not None else closing
        return RefValue(ni / base * 100, f"FY ending {end}")
    return RefValue(None, "net income not available")


def _currency_problem(fx: Fixture) -> str | None:
    stmt = fx.statements["balance_annual"]["currency"]
    price = fx.meta["currency"]
    if stmt and stmt != price:
        return f"statements in {stmt}, price in {price}: not combined (no FX rate supplied)"
    return None


def ref_pe(fx: Fixture) -> RefValue:
    price = fx.close[-1]
    q = fx.statements["income_quarterly"]
    cols = sorted(q["frame"]["columns"], reverse=True)[:4]
    eps_values = [_frame_item(q, EPS_LABELS, q["frame"]["columns"].index(c)) for c in cols]
    eps: float | None
    if len(cols) == 4 and all(v is not None for v in eps_values):
        eps = sum(v for v in eps_values if v is not None)
    else:
        a = fx.statements["income_annual"]
        newest = sorted(a["frame"]["columns"], reverse=True)[0]
        eps = _frame_item(a, EPS_LABELS, a["frame"]["columns"].index(newest))
    if eps is None:
        return RefValue(None, "diluted EPS not provided by the source")
    if (problem := _currency_problem(fx)) is not None:
        return RefValue(None, problem)
    if eps <= 0:
        return RefValue(None, "not meaningful: EPS <= 0")
    return RefValue(price / eps)


def ref_pb(fx: Fixture) -> RefValue:
    bal = fx.statements["balance_annual"]
    newest = sorted(bal["frame"]["columns"], reverse=True)[0]
    equity = _frame_item(bal, EQUITY_LABELS, bal["frame"]["columns"].index(newest))
    shares = fx.profile.get("shares_outstanding")
    if (problem := _currency_problem(fx)) is not None:
        return RefValue(None, problem)
    if equity is None or not shares:
        return RefValue(None, "equity or shares outstanding not available")
    if equity <= 0:
        return RefValue(None, "not meaningful: equity <= 0")
    return RefValue(fx.close[-1] / (equity / float(shares)))


# ------------------------------------------------------------------ agent runs


def _statement_set(doc: dict[str, Any], statement: str) -> StatementSet:
    frame = pd.DataFrame(**doc["frame"])
    periods = normalise_statement(frame, "yfinance", statement)  # type: ignore[arg-type]
    return StatementSet(
        available=bool(periods),
        reported_currency=doc.get("currency"),
        periods=[
            StatementPeriodData(
                fiscal_period_end=p.fiscal_period_end,
                items=p.items,
                validation_flags=p.validation_flags,
            )
            for p in periods
        ],
    )


async def run_agents(fx: Fixture) -> dict[str, Any]:
    sec = SecurityRef(
        symbol=fx.meta["symbol"],
        exchange=Exchange(fx.meta["exchange"]),
        currency=fx.meta["currency"],
    )
    bars = [
        Bar(
            date=date.fromisoformat(r["trade_date"]),
            open=float(r["open"]) if r["open"] else None,
            high=float(r["high"]) if r["high"] else None,
            low=float(r["low"]) if r["low"] else None,
            close=float(r["close"]),
            volume=float(r["volume"]) if r["volume"] else None,
        )
        for r in fx.rows
    ]
    technical = await TechnicalAgent(None).run(
        TechnicalInput(security=sec, analysis_period="1Y", bars=bars, currency=sec.currency)
    )
    risk = await RiskAgent(None).run(
        RiskInput(
            security=sec,
            analysis_period="1Y",
            company_name=fx.profile.get("name") or fx.meta["symbol"],
            currency=sec.currency,
            bars=[
                RiskBar(date=d, close=c, adj_close=a)
                for d, c, a in zip(fx.dates, fx.close, fx.adj_close, strict=True)
            ],
            benchmark_unavailable_reason="benchmark not part of the verification",
            as_of=fx.dates[-1],
        )
    )
    shares = fx.profile.get("shares_outstanding")
    fundamental = await FundamentalAgent(None).run(
        FundamentalInput(
            security=sec,
            analysis_period="1Y",
            latest_price=LatestPrice(value=fx.close[-1], date=fx.dates[-1], currency=sec.currency),
            profile=ProfileData(
                name=fx.profile.get("name"),
                shares_outstanding=shares,
                market_cap=fx.profile.get("market_cap"),
                currency=fx.profile.get("currency"),
            ),
            income_annual=_statement_set(fx.statements["income_annual"], "income"),
            income_quarterly=_statement_set(fx.statements["income_quarterly"], "income"),
            balance_annual=_statement_set(fx.statements["balance_annual"], "balance"),
            shares_outstanding=shares,
        )
    )
    metrics: dict[str, Any] = {}
    for agent, out in (("technical", technical), ("risk", risk), ("fundamental", fundamental)):
        for m in out.metrics:
            metrics[f"{agent}.{m.name}"] = m
    return metrics


# ------------------------------------------------------------------ comparison


@dataclass
class Row:
    security: str
    metric: str
    agent_value: float | None
    reference: float | None
    note: str

    @property
    def diff(self) -> float | None:
        if self.agent_value is None or self.reference is None:
            return None
        return abs(self.agent_value - self.reference)

    @property
    def passed(self) -> bool:
        if self.agent_value is None and self.reference is None:
            return True  # unavailable in both, for the stated reason
        if self.agent_value is None or self.reference is None:
            return False
        return self.diff is not None and self.diff <= ABS_TOL


async def compare(fx: Fixture) -> list[Row]:
    m = await run_agents(fx)
    adj = [a if a is not None else c for a, c in zip(fx.adj_close, fx.close, strict=True)]
    use_adj = all(a is not None for a in fx.adj_close)
    risk_series = adj if use_adj else fx.close
    macd = ref_macd(fx.close)
    roe, pe, pb = ref_roe(fx), ref_pe(fx), ref_pb(fx)

    def agent(name: str) -> tuple[float | None, str]:
        mv = m.get(name)
        if mv is None:
            return None, "metric not emitted"
        return mv.value, (mv.reason or mv.status or "") if mv.value is None else ""

    checks: list[tuple[str, str, float | None, str]] = [
        ("SMA 20", "technical.sma_20", ref_sma(fx.close, 20), "close"),
        ("SMA 50", "technical.sma_50", ref_sma(fx.close, 50), "close"),
        ("SMA 200", "technical.sma_200", ref_sma(fx.close, 200), "close"),
        ("EMA 12", "technical.ema_12", ref_ema_series(fx.close, 12)[-1], "close"),
        ("EMA 50", "technical.ema_50", ref_ema_series(fx.close, 50)[-1], "close"),
        ("RSI 14 (Wilder)", "technical.rsi_14", ref_rsi(fx.close, 14), "close"),
        ("MACD line (12,26)", "technical.macd_line", macd[0] if macd else None, "close"),
        ("MACD signal (9)", "technical.macd_signal", macd[1] if macd else None, "close"),
        ("MACD histogram", "technical.macd_histogram", macd[2] if macd else None, "close"),
        ("HV 20d (% ann.)", "technical.hv_20", ref_volatility(fx.close, 20), "close, log returns"),
        (
            "HV full period (% ann.)",
            "risk.volatility_annualised",
            ref_volatility(risk_series, None),
            "adj. close, log returns" if use_adj else "close, log returns",
        ),
        (
            "Max drawdown (%)",
            "risk.max_drawdown_pct",
            ref_max_drawdown(risk_series),
            "adj. close" if use_adj else "close",
        ),
        ("P/E", "fundamental.pe_ratio", pe.value, pe.reason or "price / TTM diluted EPS"),
        ("P/B", "fundamental.pb_ratio", pb.value, pb.reason or "price / (equity / shares)"),
        ("ROE (%)", "fundamental.roe", roe.value, roe.reason or ""),
    ]
    rows: list[Row] = []
    for label, name, ref, note in checks:
        value, why = agent(name)
        if value is None and ref is None:
            note = f"unavailable in both: {why or note}"
        rows.append(Row(fx.key, label, value, ref, note))
    return rows


def _fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v:,.6f}"


def render(rows: list[Row], fixtures: list[Fixture]) -> str:
    passed = sum(r.passed for r in rows)
    lines = [
        "# Calculation verification report",
        "",
        "Generated by `python -m scripts.verify_calculations` (also run in CI as "
        "`tests/verification`). Agent values come from running the real agents on the stored "
        "data; reference values are recomputed independently with plain Python loops "
        "(no pandas or numpy, no rolling windows), following the formulas in "
        "[calculations.md](calculations.md).",
        "",
        f"**Result: {passed} / {len(rows)} checks pass** (absolute tolerance {ABS_TOL:g}; "
        "agents round to 6 decimals). A metric the source data cannot support must be "
        "unavailable in both the agent and the reference, and counts as a pass with the "
        "reason shown.",
        "",
        "## Datasets (real data, captured once)",
        "",
        "| Security | Source | Bars | Window | Statements currency | Retrieved (UTC) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for fx in fixtures:
        lines.append(
            f"| {fx.key} ({fx.meta['currency']}) | [{fx.meta['source']}]({fx.meta['source_url']}) "
            f"| {len(fx.close)} | {fx.dates[0]} to {fx.dates[-1]} "
            f"| {fx.statements['balance_annual']['currency']} "
            f"| {fx.meta['retrieved_at']['prices']} |"
        )
    lines += [
        "",
        "Files: `backend/tests/fixtures/verification/<EXCHANGE>_<SYMBOL>/` (`meta.json` holds "
        "the provenance).",
        "",
        "## Results",
        "",
        "| Security | Metric | Agent value | Reference value | Abs diff | Result | Note |",
        "| --- | --- | ---: | ---: | ---: | --- | --- |",
    ]
    for r in rows:
        diff = "n/a" if r.diff is None else f"{r.diff:.2e}"
        lines.append(
            f"| {r.security} | {r.metric} | {_fmt(r.agent_value)} | {_fmt(r.reference)} "
            f"| {diff} | {'PASS' if r.passed else '**FAIL**'} | {r.note} |"
        )
    lines += [
        "",
        "## Notes",
        "",
        "- **Technical** metrics use the raw (unadjusted) close, as the Technical agent does. "
        "**Risk** metrics use the adjusted close when every bar has one (risk agent rule).",
        "- **EMA** is seeded with the simple mean of the first n values (docs/calculations.md), "
        "so values differ from libraries that seed with the first price.",
        "- **P/E** needs diluted EPS. The yfinance statements captured here contain no "
        "`Diluted EPS` row for either company, so P/E is reported as unavailable by both the "
        "agent and the reference (with a key, FMP or SEC EDGAR supply EPS).",
        "- **INFY**: Yahoo reports Infosys's statements in USD while the NSE price is in INR. "
        "Price-based ratios (P/E, P/B) are therefore not computed: CLAUDE.md rule 9 forbids "
        "mixing currencies without a documented FX conversion. ROE uses statement values only.",
        "",
        "*For research and educational purposes only. Not investment advice.*",
        "",
    ]
    return "\n".join(lines)


async def verify() -> tuple[list[Row], list[Fixture]]:
    fixtures = [load(p) for p in sorted(FIXTURES.iterdir()) if (p / "meta.json").exists()]
    rows: list[Row] = []
    for fx in fixtures:
        rows.extend(await compare(fx))
    return rows, fixtures


def main() -> int:
    rows, fixtures = asyncio.run(verify())
    REPORT.write_text(render(rows, fixtures), encoding="utf-8")
    failed = [r for r in rows if not r.passed]
    print(f"{len(rows) - len(failed)}/{len(rows)} checks pass -> {REPORT}")
    for r in failed:
        print(f"FAIL {r.security} {r.metric}: agent={r.agent_value} reference={r.reference}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
