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
from app.agents.risk import assessment as asm
from app.agents.risk import qualitative as ql
from app.agents.risk import risk_metrics as rm
from app.agents.risk.conflicts import conflicting_findings
from app.agents.risk.data_checks import check_information
from app.agents.risk.financial_risks import financial_risks
from app.agents.risk.scenarios import build_drivers, generate_scenarios
from app.agents.risk.schemas import (
    CrossAgentConflict,
    DrawdownChart,
    DrawdownInfo,
    Evidence,
    HistoricalVolatility,
    MaximumDrawdown,
    MethodologyEntry,
    ReturnHistogram,
    RiskConfig,
    RiskFlag,
    RiskInput,
    RiskOutput,
)
from app.agents.risk.sector_risks import assess_sector_risks
from app.llm.client import LLMClient
from app.llm.guardrails import extract_numbers, narrate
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
        MethodologyEntry(
            metric="Volatility label",
            formula=(
                f"HV / reference: > {cfg.hv_high_ratio} relatively high, < {cfg.hv_low_ratio} "
                "relatively low, else moderate"
            ),
            notes=(
                "Reference = benchmark HV over the same dates; if unavailable, the median "
                f"{cfg.hv_reference_window}-day rolling HV over the last {cfg.hv_reference_days} closes."
            ),
        ),
        MethodologyEntry(
            metric="Maximum drawdown %",
            formula="((Trough - Previous Peak) / Previous Peak) x 100",
            notes=(
                f"Downside risk: below {cfg.mdd_high_pct:.0f}% high, below "
                f"{cfg.mdd_moderate_pct:.0f}% moderate, else low."
            ),
        ),
        MethodologyEntry(
            metric="Overall risk level",
            formula="volatility 0-2 + drawdown 0-2 + financial risks 0-4 + sector risks 0-2",
            notes=(
                f"high >= {cfg.overall_high_points}, moderate >= {cfg.overall_moderate_points}, "
                "otherwise low."
            ),
        ),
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
        roll20 = rm.rolling_volatility(close, 20) if n else pd.Series(dtype=float)
        roll60 = rm.rolling_volatility(close, 60) if n else pd.Series(dtype=float)
        hv60 = roll60.dropna()
        metrics.append(
            _m(
                "hv_60",
                float(hv60.iloc[-1]) if len(hv60) else None,
                "% annualised",
                "60-day rolling volatility",
                period="60d",
                reason=f"needs 61 valid closes, has {n}",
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
        bench_close: pd.Series | None = None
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
                bench_close = bench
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
        fin_risks = financial_risks(x.statements, x.fundamental, cfg)
        flags.extend(
            RiskFlag(
                id=r.id,
                category="financial",
                severity=r.severity or "low",
                title=r.name,
                detail=r.reason,
                evidence=[e.metric for e in r.evidence],
            )
            for r in fin_risks
            if r.status == "identified"
        )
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
        sector = assess_sector_risks(x.sector, x.industry, x.news)
        for item in sector.items:
            supported = item.status == "supported_by_news"
            flags.append(
                RiskFlag(
                    id=item.id,
                    category="sector",
                    severity="low",
                    title=f"{sector.matched_profile}: {item.category}",
                    detail=f"{item.theme} {item.note}",
                    evidence=[a.url for a in item.articles],
                    general=not supported,
                )
            )
        themes = [i.theme for i in sector.items]
        if not sector.available:
            limitations.append(f"Sector risks: {sector.reason}.")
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
                                title=f"Could not be verified: {e.event_type.replace('_', ' ')}",
                                detail=f"'{e.title}': " + "; ".join(e.unverified_reasons) + ".",
                                evidence=[s.url for s in e.sources],
                            )
                        )
        flags.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.general, f.category))

        conflicting = conflicting_findings(x.fundamental, x.technical, x.news, cfg)
        conflicts = [
            CrossAgentConflict(
                rule_id=c.id,
                title=c.topic,
                finding_a=Evidence(**c.finding_a.model_dump()),
                finding_b=Evidence(**c.finding_b.model_dump()),
            )
            for c in conflicting
        ]

        # ---- Module 6 sections: volatility (A), drawdown (B), information (F)
        hv_section = self._volatility_section(x, close, roll20, roll60, bench_close)
        mdd_section = self._drawdown_section(cfg, close, dd, basis)
        issues = check_information(
            bar_dates=dates,
            price_quality=x.price_quality_score,
            analysis_period=x.analysis_period,
            as_of=x.as_of,
            statements=x.statements,
            fundamental=x.fundamental,
            technical=x.technical,
            news=x.news,
            agent_errors=x.agent_errors,
            cfg=cfg,
        )
        metrics.append(
            _m(
                "current_drawdown_pct",
                mdd_section.current_drawdown_pct,
                "%",
                "(latest close - highest close in period) / highest close x 100",
            )
        )
        metrics.append(
            _m(
                "benchmark_volatility_annualised",
                hv_section.benchmark_hv,
                "% annualised",
                "benchmark std(log returns, ddof=1) x sqrt(252) x 100, same dates",
                reason=hv_section.benchmark_reason or "benchmark not available",
                status="unavailable",
            )
        )
        drivers = build_drivers(
            financial=fin_risks,
            signals=ql.signals(x.fundamental, x.technical, x.news),
            sector=sector,
            drawdown=mdd_section,
            volatility_label=hv_section.label,
            conflicts=conflicting,
            issues=issues,
            cfg=cfg,
        )
        scenarios, scen_warnings = await generate_scenarios(self.llm, x.company_name, drivers)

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

        overall = asm.overall_risk(hv_section, mdd_section, fin_risks, sector, cfg)
        disagreements = (
            sum(1 for a in x.news.articles if "model_disagreement" in a.flags) if x.news else 0
        )
        unc = asm.uncertainty(
            vol=hv_section,
            mdd=mdd_section,
            financial=fin_risks,
            sector=sector,
            conflicts=conflicting,
            issues=issues,
            price_source=x.provenance[0].source if x.provenance else None,
            model_disagreements=disagreements,
            extra_limitations=limitations,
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
            limitations=unc.limitations,
            sector_considerations=themes,
            agent_statuses=statuses,
            benchmark=bench_info,
            methodology=methodology(cfg),
            config=cfg,
            warnings=scen_warnings,
            historical_volatility=hv_section,
            maximum_drawdown=mdd_section,
            financial_risks=fin_risks,
            sector_risks=sector,
            conflicting_findings=conflicting,
            missing_or_outdated=issues,
            uncertainty=unc,
            overall_risk=overall,
        )
        if n == 0:
            output.error = "no valid closes"

        summary_tpl = asm.summary_template(
            overall, hv_section, mdd_section, fin_risks, sector, conflicting, DISCLAIMER_SENTENCE
        )
        narration = await narrate(
            self.llm,
            system=load_prompt("risk"),
            user=(
                "Explain the overall historical risk level in simple language (4-6 sentences). "
                "Give the reason behind EVERY identified risk listed, using only the numbers "
                "provided. Do not predict anything and give no advice. "
                f"End with: '{DISCLAIMER_SENTENCE}' Data:\n" + _payload(output)
            ),
            allowed_numbers=[*_allowed(output), *(v for _r, v in extract_numbers(summary_tpl))],
            template_text=summary_tpl,
        )
        output.summary_text = narration.text
        overall.summary = narration.text
        overall.summary_method = "llm" if narration.llm_used else "template"
        output.llm_used = narration.llm_used or any(s.method == "llm" for s in scenarios)
        output.warnings.extend(narration.warnings)
        return output

    @staticmethod
    def _volatility_section(
        x: RiskInput,
        close: pd.Series,
        roll20: pd.Series,
        roll60: pd.Series,
        bench_close: pd.Series | None,
    ) -> HistoricalVolatility:
        cfg = x.config
        stats = rm.volatility_stats(close) if len(close) > 2 else None
        own, own_reason = (
            rm.own_median_hv(close, cfg.hv_reference_window, cfg.hv_reference_days)
            if len(close)
            else (None, "no closes")
        )
        bench_hv: float | None = None
        bench_reason: str | None = x.benchmark_unavailable_reason or "benchmark not available"
        if x.benchmark is not None and x.benchmark.currency != x.currency:
            bench_reason = f"benchmark currency {x.benchmark.currency} differs from {x.currency}"
        elif bench_close is not None:
            bench_hv, used = rm.aligned_benchmark_hv(close, bench_close)
            bench_reason = (
                None if bench_hv is not None else f"only {used} common dates with the benchmark"
            )
        hv = stats.annualised_log if stats else None
        label, basis, why = rm.volatility_label(
            hv, bench_hv, own, cfg.hv_high_ratio, cfg.hv_low_ratio
        )

        def series(s: pd.Series) -> list[float | None]:
            return [None if math.isnan(v) else round(float(v), 6) for v in s.tolist()]

        return HistoricalVolatility(
            available=stats is not None,
            reason=None if stats else f"needs 3 valid closes, has {len(close)}",
            period_start=stats.period_start if stats else None,
            period_end=stats.period_end if stats else None,
            n_returns=stats.n_returns if stats else 0,
            daily_std=_num(stats.daily_std_log, 10) if stats else None,
            annualised_hv=_num(hv, 10),
            daily_std_simple=_num(stats.daily_std_simple, 10) if stats else None,
            annualised_hv_simple=_num(stats.annualised_simple, 10) if stats else None,
            rolling_20d=_num(float(roll20.dropna().iloc[-1]), 10) if roll20.notna().any() else None,
            rolling_60d=_num(float(roll60.dropna().iloc[-1]), 10) if roll60.notna().any() else None,
            rolling_dates=list(close.index),
            rolling_20d_series=series(roll20),
            rolling_60d_series=series(roll60),
            benchmark_symbol=x.benchmark.symbol if x.benchmark else None,
            benchmark_name=x.benchmark.name if x.benchmark else None,
            benchmark_hv=_num(bench_hv, 10),
            benchmark_reason=bench_reason,
            own_median_hv=_num(own, 10),
            own_median_reason=own_reason,
            label=label,  # type: ignore[arg-type]
            label_basis=basis,  # type: ignore[arg-type]
            label_reason=why,
        )

    @staticmethod
    def _drawdown_section(
        cfg: RiskConfig, close: pd.Series, dd: rm.Drawdown | None, basis: str
    ) -> MaximumDrawdown:
        if dd is None:
            return MaximumDrawdown(
                available=False, reason="needs at least 2 valid closes", price_basis=basis
            )
        pct = rm.mdd_pct(dd.peak_value, dd.trough_value)
        if dd.max_drawdown == 0:
            status, end = "no drawdown", None
        elif dd.recovery_date is not None:
            status, end = "recovered", dd.recovery_date
        else:
            status, end = "not recovered within the period", close.index[-1]
        return MaximumDrawdown(
            available=True,
            max_drawdown_pct=_num(pct, 10),
            peak_date=dd.peak_date,
            peak_price=_num(dd.peak_value, 10),
            trough_date=dd.trough_date,
            trough_price=_num(dd.trough_value, 10),
            recovery_date=dd.recovery_date,
            recovery_status=status,  # type: ignore[arg-type]
            drawdown_duration_days=(end - dd.peak_date).days if end is not None else 0,
            peak_to_trough_trading_days=dd.peak_to_trough_days,
            current_drawdown_pct=_num(rm.current_drawdown_pct(close), 10),
            underwater_dates=list(close.index),
            underwater_pct=[round(float(v) * 100, 6) for v in dd.underwater.tolist()],
            downside_risk_level=rm.downside_risk_level(  # type: ignore[arg-type]
                pct, cfg.mdd_high_pct, cfg.mdd_moderate_pct
            ),
            price_basis=basis,
        )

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
            "volatility_label": (
                {
                    "label": o.historical_volatility.label,
                    "reason": o.historical_volatility.label_reason,
                }
                if o.historical_volatility
                else None
            ),
            "identified_financial_risks": [
                {"name": r.name, "severity": r.severity, "reason": r.reason}
                for r in o.financial_risks
                if r.status == "identified"
            ],
            "sector_risks_with_news": [
                s.theme
                for s in (o.sector_risks.items if o.sector_risks else [])
                if s.status == "supported_by_news"
            ],
            "overall_risk": (
                {
                    "level": o.overall_risk.level,
                    "score": o.overall_risk.score,
                    "max_score": o.overall_risk.max_score,
                }
                if o.overall_risk
                else None
            ),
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
