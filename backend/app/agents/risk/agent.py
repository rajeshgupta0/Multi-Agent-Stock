"""Risk agent: historical risk metrics (Python), financial and sector flags, cross-agent
conflicts, missing-information checks, qualitative scenarios and a data-confidence score.

Metrics describe the past only. See docs/agents.md and docs/calculations.md → "Risk metrics".
"""

from __future__ import annotations

import json
import math
from typing import Any, ClassVar

import pandas as pd

from app.agents.common.base import BaseAgent
from app.agents.common.schemas import DataGap, Finding, MetricValue
from app.agents.registry import register_agent
from app.agents.risk import qualitative as ql
from app.agents.risk import risk_metrics as rm
from app.agents.risk.scenarios import generate_scenarios
from app.agents.risk.schemas import (
    DrawdownChart,
    DrawdownInfo,
    MethodologyEntry,
    ReturnHistogram,
    RiskConfig,
    RiskFlag,
    RiskInput,
    RiskOutput,
)
from app.llm.client import LLMClient
from app.llm.guardrails import narrate
from app.llm.prompts import load_prompt

DISCLAIMER_SENTENCE = "These measures describe past behaviour and are not predictions."
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _num(v: float | None, digits: int = 6) -> float | None:
    if v is None or math.isnan(v) or math.isinf(v):
        return None
    return round(float(v), digits)


def _m(
    name: str,
    value: float | None,
    unit: str,
    formula: str,
    *,
    period: str | None = None,
    inputs: dict[str, Any] | None = None,
    reason: str | None = None,
    status: str = "insufficient_data",
) -> MetricValue:
    v = _num(value)
    return MetricValue(
        name=name,
        value=v,
        unit=unit,
        period=period,
        formula=formula,
        inputs=inputs or {},
        status="ok" if v is not None else status,  # type: ignore[arg-type]
        reason=None if v is not None else (reason or "not enough data"),
    )


def methodology(cfg: RiskConfig) -> list[MethodologyEntry]:
    c = int(cfg.var_confidence * 100)
    return [
        MethodologyEntry(
            metric="Daily return", formula="r_t = C_t / C_(t-1) - 1 (adjusted close when available)"
        ),
        MethodologyEntry(
            metric="Historical volatility",
            formula="std(ln(C_t/C_(t-1)), ddof=1) x sqrt(252) x 100",
            notes="Same implementation as the Technical agent.",
        ),
        MethodologyEntry(
            metric="Maximum drawdown",
            formula="min_t (C_t / max(C_0..C_t) - 1)",
            notes="Peak, trough and recovery dates; durations in trading days (bars).",
        ),
        MethodologyEntry(
            metric=f"Historical VaR {c}% (1-day)",
            formula=f"-quantile(r, {1 - cfg.var_confidence:.2f}) (linear interpolation)",
            notes=f"Needs {cfg.min_returns_var} returns. Historical, not predictive.",
        ),
        MethodologyEntry(metric=f"Historical CVaR {c}%", formula="-mean(r | r <= quantile)"),
        MethodologyEntry(
            metric="Beta / correlation",
            formula="cov(r_s, r_b) / var(r_b); Pearson r",
            notes=f"Dates inner-joined; needs {cfg.min_overlap_returns} overlapping returns; same currency only.",
        ),
        MethodologyEntry(
            metric="Downside deviation", formula="sqrt(mean(min(r, 0)^2)) x sqrt(252) x 100"
        ),
        MethodologyEntry(
            metric="Worst day / week / month",
            formula="min simple return per day, Friday-ending week, calendar month",
        ),
        MethodologyEntry(metric="Down days", formula="share of daily returns < 0 x 100"),
    ]


@register_agent
class RiskAgent(BaseAgent[RiskInput, RiskOutput]):
    name: ClassVar[str] = "risk"
    version: ClassVar[str] = "1.0.0"
    description: ClassVar[str] = (
        "Historical risk metrics (volatility, drawdown, VaR/CVaR, beta), financial and sector "
        "risk flags, cross-agent conflicts, missing information, qualitative scenarios and a "
        "data-confidence rating."
    )
    input_model = RiskInput
    output_model = RiskOutput

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm

    async def _run(self, x: RiskInput) -> RiskOutput:
        cfg = x.config
        bars = sorted({b.date: b for b in x.bars}.values(), key=lambda b: b.date)
        n = len(bars)
        use_adj = n > 0 and all(b.adj_close is not None for b in bars)
        dates = [b.date for b in bars]
        close = pd.Series(
            [float(b.adj_close if use_adj and b.adj_close else b.close) for b in bars],
            index=dates,
            dtype=float,
        )
        returns = rm.simple_returns(close) if n > 1 else pd.Series(dtype=float)
        basis = "adjusted close" if use_adj else "close"
        common = {"bars": n, "returns": len(returns), "basis": basis}
        metrics: list[MetricValue] = []
        limitations = [
            "All metrics describe the historical price series and do not predict future returns.",
            "VaR and CVaR are historical: they assume the past distribution of daily returns, which may not repeat.",
            "Trading-day counts and staleness checks count weekdays and do not exclude exchange holidays.",
        ]
        if not use_adj and n:
            limitations.append(
                "Returns use unadjusted closes, so stock splits or large dividends can appear as price moves."
            )

        # ---- volatility (shared implementation)
        vol = rm.period_volatility(close) if n > 2 else None
        metrics.append(
            _m(
                "volatility_annualised",
                vol,
                "% annualised",
                "std(log returns, ddof=1) x sqrt(252) x 100",
                period=x.analysis_period,
                inputs=common,
            )
        )
        hv20 = rm.rolling_volatility(close, 20).dropna() if n > 21 else pd.Series(dtype=float)
        metrics.append(
            _m(
                "hv_20",
                float(hv20.iloc[-1]) if len(hv20) else None,
                "% annualised",
                "20-day rolling volatility",
                period="20d",
                reason=f"needs 21 valid closes, has {n}",
            )
        )

        # ---- drawdown
        dd = rm.max_drawdown(close)
        drawdown = DrawdownInfo(max_drawdown=None, reason="needs at least 2 valid closes")
        chart = None
        if dd is not None:
            drawdown = DrawdownInfo(
                max_drawdown=_num(dd.max_drawdown),
                peak_date=dd.peak_date,
                peak_close=_num(dd.peak_value),
                trough_date=dd.trough_date,
                trough_close=_num(dd.trough_value),
                recovery_date=dd.recovery_date,
                recovered=dd.recovery_date is not None or dd.max_drawdown == 0,
                peak_to_trough_days=dd.peak_to_trough_days,
                peak_to_recovery_days=dd.peak_to_recovery_days,
            )
            chart = DrawdownChart(
                dates=dates,
                drawdown=[round(float(v), 6) for v in dd.underwater.tolist()],
                close=[round(v, 6) for v in close.tolist()],
            )
        metrics.append(
            _m(
                "max_drawdown_pct",
                dd.max_drawdown * 100 if dd else None,
                "%",
                "min(C_t / running peak - 1) x 100",
                period=x.analysis_period,
                inputs={
                    "peak_date": str(dd.peak_date) if dd else None,
                    "trough_date": str(dd.trough_date) if dd else None,
                },
            )
        )
        metrics.append(
            _m(
                "drawdown_duration_days",
                float(dd.peak_to_trough_days) if dd else None,
                "trading days",
                "bars from peak to trough",
            )
        )

        # ---- VaR / CVaR
        c_pct = round(cfg.var_confidence * 100)
        var = (
            rm.historical_var(returns, cfg.var_confidence)
            if len(returns) >= cfg.min_returns_var
            else None
        )
        need_var = f"needs {cfg.min_returns_var} daily returns, has {len(returns)}"
        metrics.append(
            _m(
                f"var_{c_pct}_1d_pct",
                var.var * 100 if var else None,
                "% (1-day, historical)",
                f"-quantile(r, {1 - cfg.var_confidence:.2f}) x 100",
                reason=need_var,
                inputs=common,
            )
        )
        metrics.append(
            _m(
                f"cvar_{c_pct}_1d_pct",
                var.cvar * 100 if var else None,
                "% (1-day, historical)",
                "-mean(r | r <= quantile) x 100",
                reason=need_var,
                inputs={**common, "tail_returns": var.tail_n if var else None},
            )
        )

        # ---- beta / correlation
        beta_res = None
        bench_info: dict[str, str | None] = {
            "symbol": None,
            "name": None,
            "status": "unavailable",
            "reason": x.benchmark_unavailable_reason,
        }
        if x.benchmark is not None:
            bench_info.update(symbol=x.benchmark.symbol, name=x.benchmark.name)
            if x.benchmark.currency != x.currency:
                bench_info["reason"] = (
                    f"benchmark currency {x.benchmark.currency} differs from {x.currency}; not compared"
                )
            else:
                b_adj = all(b.adj_close is not None for b in x.benchmark.bars)
                bench = pd.Series(
                    [
                        float(b.adj_close if b_adj and b.adj_close else b.close)
                        for b in x.benchmark.bars
                    ],
                    index=[b.date for b in x.benchmark.bars],
                    dtype=float,
                )
                res, overlap = rm.beta_correlation(close, bench)
                if res is not None and overlap >= cfg.min_overlap_returns:
                    beta_res = res
                    bench_info.update(status="ok", reason=None)
                else:
                    bench_info["reason"] = (
                        f"needs {cfg.min_overlap_returns} overlapping daily returns, has {overlap}"
                    )
        beta_reason = bench_info["reason"] or "benchmark not available"
        b_inputs = {
            "benchmark": bench_info["symbol"],
            "overlap_returns": beta_res.n_overlap if beta_res else None,
        }
        metrics.append(
            _m(
                "beta",
                beta_res.beta if beta_res else None,
                "ratio",
                "cov(r_s, r_b) / var(r_b)",
                reason=beta_reason,
                inputs=b_inputs,
                status="unavailable",
            )
        )
        metrics.append(
            _m(
                "correlation",
                beta_res.correlation if beta_res else None,
                "ratio",
                "Pearson r of daily returns",
                reason=beta_reason,
                inputs=b_inputs,
                status="unavailable",
            )
        )

        # ---- other descriptive statistics
        ddev = rm.downside_deviation(returns)
        metrics.append(
            _m(
                "downside_deviation_pct",
                ddev * 100 if ddev is not None else None,
                "% annualised",
                "sqrt(mean(min(r,0)^2)) x sqrt(252) x 100",
            )
        )
        for name, rule, label in (
            ("worst_day_pct", None, "day"),
            ("worst_week_pct", "W-FRI", "week"),
            ("worst_month_pct", "ME", "month"),
        ):
            w = rm.worst_period(close, rule) if n > 1 else None
            metrics.append(
                _m(
                    name,
                    w.ret * 100 if w else None,
                    "%",
                    f"min simple return per {label} x 100",
                    inputs={"end_date": w.end_date.isoformat() if w else None},
                )
            )
        down = rm.pct_down_days(returns)
        metrics.append(
            _m(
                "pct_down_days",
                down * 100 if down is not None else None,
                "%",
                "share of daily returns < 0 x 100",
            )
        )

        # ---- histogram
        hist = None
        if len(returns):
            edges, counts = rm.histogram(returns, cfg.histogram_bins)
            hist = ReturnHistogram(
                bin_edges=edges,
                counts=counts,
                var=_num(var.var) if var else None,
                cvar=_num(var.cvar) if var else None,
                n_returns=len(returns),
            )

        # ---- statuses of the other agents
        statuses: dict[str, str] = {}
        for agent, out in (
            ("fundamental", x.fundamental),
            ("technical", x.technical),
            ("news_sentiment", x.news),
        ):
            err = x.agent_errors.get(agent)
            if out is not None:
                statuses[agent] = out.status
            else:  # "failed" when the agent ran (or its input failed); "missing" when not run
                statuses[agent] = "failed" if err and err != "not requested" else "missing"

        # ---- flags
        flags: list[RiskFlag] = []
        flags.extend(self._market_flags(cfg, vol, dd, beta_res))
        flags.extend(ql.financial_flags(x.fundamental, cfg))
        info = ql.information_flags(
            last_bar=dates[-1] if dates else None,
            as_of=x.as_of,
            fundamental=x.fundamental,
            news=x.news,
            statuses=statuses,
            errors=x.agent_errors,
            cfg=cfg,
        )
        flags.extend(info)
        sector_name, themes = ql.sector_themes(x.sector, x.industry)
        for i, theme in enumerate(themes):
            flags.append(
                RiskFlag(
                    id=f"sector_{i + 1}",
                    category="sector",
                    severity="low",
                    title=f"{sector_name}: general consideration",
                    detail=f"{theme} {ql.GENERAL_LABEL}",
                    general=True,
                )
            )
        if not themes:
            limitations.append("No general sector themes are configured for this company's sector.")
        events = []
        if x.news is not None:
            for e in x.news.corporate_events:
                if e.event_type != "other":
                    events.append(
                        {
                            "id": f"event_{e.cluster_id}",
                            "type": e.event_type,
                            "title": e.title,
                            "confirmation": e.confirmation,
                        }
                    )
                    if e.verification == "unverified":
                        flags.append(
                            RiskFlag(
                                id=f"unverified_event_{e.cluster_id}",
                                category="event",
                                severity="low",
                                title=f"Unverified report: {e.event_type.replace('_', ' ')}",
                                detail=f"'{e.title}': " + "; ".join(e.unverified_reasons) + ".",
                                evidence=[s.url for s in e.sources],
                            )
                        )
        flags.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.general, f.category))

        conflicts = ql.cross_agent_conflicts(ql.signals(x.fundamental, x.technical, x.news), cfg)
        scenarios, scen_warnings = await generate_scenarios(
            self.llm, x.company_name, [f for f in flags if not f.general], conflicts, events[:5]
        )

        stale_prices = any(f.id in ("stale_prices", "no_prices") for f in info)
        stale_statements = (
            any(f.id == "stale_statements" for f in info)
            or ql.latest_statement_date(x.fundamental) is None
        )
        confidence = ql.data_confidence(
            price_quality=x.price_quality_score,
            n_bars=n,
            statuses=statuses,
            stale_prices=stale_prices,
            stale_statements=stale_statements,
            benchmark_ok=beta_res is not None,
        )
        for agent, status in statuses.items():
            if status in ("failed", "missing"):
                limitations.append(
                    f"{agent.replace('_', ' ').title()} findings are not included ({x.agent_errors.get(agent, status)})."
                )
        if beta_res is None:
            limitations.append(f"Beta and correlation are not available: {beta_reason}.")
        if themes:
            limitations.append(
                "Sector themes are general considerations for the sector, not findings about this company."
            )

        gaps = [
            DataGap(field=m.name, reason=m.reason or m.status, impact=f"{m.name} not shown")
            for m in metrics
            if m.value is None
        ]
        output = RiskOutput(
            agent_name=self.name,
            agent_version=self.version,
            security=x.security,
            analysis_period=x.analysis_period,
            inputs_summary={
                "valid_closes": n,
                "first_date": dates[0].isoformat() if dates else None,
                "last_date": dates[-1].isoformat() if dates else None,
                "currency": x.currency,
                "return_basis": basis,
                "sector": x.sector,
                "industry": x.industry,
            },
            metrics=metrics,
            findings=self._findings(flags, conflicts),
            data_gaps=gaps,
            provenance=[
                *x.provenance,
                *([x.benchmark.provenance] if x.benchmark and x.benchmark.provenance else []),
            ],
            status="failed"
            if n == 0
            else (
                "partial"
                if gaps or any(s != "completed" for s in statuses.values())
                else "completed"
            ),
            drawdown=drawdown,
            drawdown_chart=chart,
            return_histogram=hist,
            risk_flags=flags,
            cross_agent_conflicts=conflicts,
            scenarios=scenarios,
            data_confidence=confidence,
            limitations=limitations,
            sector_considerations=themes,
            agent_statuses=statuses,
            benchmark=bench_info,
            methodology=methodology(cfg),
            config=cfg,
            warnings=scen_warnings,
        )
        if n == 0:
            output.error = "no valid closes"

        narration = await narrate(
            self.llm,
            system=load_prompt("risk"),
            user=(
                "Explain these historical risk measures and flags in plain language (3-5 sentences). "
                f"Mention the data confidence level. End with: '{DISCLAIMER_SENTENCE}' Data:\n"
                + _payload(output)
            ),
            allowed_numbers=_allowed(output),
            template_text=template_text(output),
        )
        output.summary_text = narration.text
        output.llm_used = narration.llm_used or any(s.method == "llm" for s in scenarios)
        output.warnings.extend(narration.warnings)
        return output

    @staticmethod
    def _market_flags(
        cfg: RiskConfig, vol: float | None, dd: rm.Drawdown | None, beta: rm.BetaResult | None
    ) -> list[RiskFlag]:
        flags: list[RiskFlag] = []
        if vol is not None and vol > cfg.volatility_high_pct:
            flags.append(
                RiskFlag(
                    id="high_volatility",
                    category="market",
                    severity="medium",
                    title="High historical volatility",
                    detail=f"Annualised volatility was {vol:.1f}%, above the {cfg.volatility_high_pct:.0f}% threshold.",
                    evidence=["volatility_annualised"],
                )
            )
        if dd is not None and dd.max_drawdown < cfg.drawdown_severe:
            flags.append(
                RiskFlag(
                    id="severe_drawdown",
                    category="market",
                    severity="high" if dd.max_drawdown < 2 * cfg.drawdown_severe else "medium",
                    title="Large peak-to-trough decline",
                    detail=(
                        f"The largest decline was {dd.max_drawdown * 100:.1f}% from {dd.peak_date.isoformat()} to "
                        f"{dd.trough_date.isoformat()}"
                        + ("" if dd.recovery_date else ", not recovered")
                        + "."
                    ),
                    evidence=["max_drawdown_pct"],
                )
            )
        if beta is not None and beta.beta > cfg.beta_high:
            flags.append(
                RiskFlag(
                    id="high_beta",
                    category="market",
                    severity="low",
                    title="Larger moves than the benchmark",
                    detail=f"Beta was {beta.beta:.2f} over {beta.n_overlap} overlapping daily returns (threshold {cfg.beta_high:.1f}).",
                    evidence=["beta"],
                )
            )
        return flags

    @staticmethod
    def _findings(flags: list[RiskFlag], conflicts: list[Any]) -> list[Finding]:
        out = [
            Finding(
                id=f.id,
                title=f.title,
                detail=f.detail,
                direction="negative" if not f.general else "neutral",
                evidence=f.evidence,
                confidence="high" if f.category in ("market", "financial") else "medium",
            )
            for f in flags
            if not f.general
        ]
        out.extend(
            Finding(
                id=c.rule_id,
                title=c.title,
                detail=f"{c.finding_a.statement} {c.finding_b.statement}",
                direction="mixed",
                confidence="medium",
            )
            for c in conflicts
        )
        return out


def _payload(o: RiskOutput) -> str:
    return json.dumps(
        {
            "metrics": [
                {
                    "name": m.name,
                    "value": m.value,
                    "unit": m.unit,
                    "status": m.status,
                    "reason": m.reason,
                }
                for m in o.metrics
            ],
            "drawdown": o.drawdown.model_dump(mode="json") if o.drawdown else None,
            "flags": [
                {"title": f.title, "severity": f.severity, "detail": f.detail}
                for f in o.risk_flags
                if not f.general
            ][:10],
            "conflicts": [c.title for c in o.cross_agent_conflicts],
            "data_confidence": o.data_confidence.level if o.data_confidence else None,
        },
        default=str,
        ensure_ascii=False,
    )


def _allowed(o: RiskOutput) -> list[float | None]:
    nums: list[float | None] = [m.value for m in o.metrics]
    nums.extend(round(m.value, 1) for m in o.metrics if m.value is not None)
    nums.extend(round(m.value, 2) for m in o.metrics if m.value is not None)
    if o.drawdown:
        nums.extend(
            [o.drawdown.peak_close, o.drawdown.trough_close, o.drawdown.peak_to_recovery_days]
        )
    if o.config:
        nums.extend([o.config.var_confidence * 100, 1.0, 252.0, 20.0])
    if o.data_confidence:
        nums.append(o.data_confidence.score)
    return nums


def template_text(o: RiskOutput) -> str:
    def val(name: str) -> float | None:
        m = o.metric(name)
        return m.value if m and m.status == "ok" else None

    parts: list[str] = []
    vol = val("volatility_annualised")
    if vol is not None:
        parts.append(f"Annualised historical volatility was {vol:.1f}%.")
    mdd = val("max_drawdown_pct")
    if mdd is not None and o.drawdown and o.drawdown.peak_date and o.drawdown.trough_date:
        parts.append(
            f"The largest peak-to-trough decline was {mdd:.1f}% ({o.drawdown.peak_date.isoformat()} to "
            f"{o.drawdown.trough_date.isoformat()}), "
            + ("since recovered." if o.drawdown.recovery_date else "not yet recovered.")
        )
    var = next((m for m in o.metrics if m.name.startswith("var_") and m.value is not None), None)
    if var is not None:
        parts.append(f"Historical 1-day VaR was {var.value:.2f}%.")
    beta = val("beta")
    parts.append(
        f"Beta versus the benchmark was {beta:.2f}."
        if beta is not None
        else "Beta is not available."
    )
    serious = [f for f in o.risk_flags if f.severity == "high" and not f.general]
    if serious:
        parts.append("High-severity flags: " + ", ".join(f.title.lower() for f in serious) + ".")
    if o.cross_agent_conflicts:
        parts.append(
            f"{len(o.cross_agent_conflicts)} conflicting finding(s) between agents are listed side by side."
        )
    if o.data_confidence:
        parts.append(f"Data confidence is {o.data_confidence.level}.")
    if not parts:
        parts.append("Not enough price history was available to compute risk measures.")
    parts.append(DISCLAIMER_SENTENCE)
    return " ".join(parts)
