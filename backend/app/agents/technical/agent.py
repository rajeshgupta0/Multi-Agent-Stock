"""Technical Analysis agent: indicators, predefined conditions, chart data, explanation."""

from __future__ import annotations

import json
import math
from datetime import date
from typing import Any

import pandas as pd

from app.agents.common.base import BaseAgent
from app.agents.common.schemas import DataGap, Finding, MetricValue
from app.agents.registry import register_agent
from app.agents.technical import conditions as cond
from app.agents.technical import indicators as ind
from app.agents.technical.schemas import (
    ChartData,
    ChartMarker,
    CrossoverOut,
    MethodologyEntry,
    TechnicalConfig,
    TechnicalInput,
    TechnicalOutput,
)
from app.llm.client import LLMClient
from app.llm.guardrails import narrate
from app.llm.prompts import load_prompt

DISCLAIMER_SENTENCE = "These indicators describe historical conditions and are not predictions."


def _num(v: Any) -> float | None:
    if v is None:
        return None
    f = float(v)
    return None if math.isnan(f) or math.isinf(f) else round(f, 6)


def _series(s: pd.Series) -> list[float | None]:
    return [_num(v) for v in s.tolist()]


def _metric(
    name: str,
    value: float | None,
    unit: str,
    formula: str,
    period: str,
    inputs: dict[str, Any],
    required: int,
    available: int,
) -> MetricValue:
    if available < required or value is None:
        return MetricValue(
            name=name,
            value=None,
            unit=unit,
            period=period,
            formula=formula,
            inputs=inputs,
            status="insufficient_data",
            reason=ind.needs(required, available),
        )
    return MetricValue(
        name=name, value=_num(value), unit=unit, period=period, formula=formula, inputs=inputs
    )


def methodology(cfg: TechnicalConfig) -> list[MethodologyEntry]:
    return [
        MethodologyEntry(
            indicator="SMA",
            formula="SMA(n)_t = mean(C_{t-n+1} … C_t)",
            period=", ".join(str(n) for n in cfg.sma_periods),
            notes="First n−1 values are undefined.",
        ),
        MethodologyEntry(
            indicator="EMA",
            formula="EMA_t = α·C_t + (1−α)·EMA_{t−1}, α = 2/(n+1)",
            period=", ".join(str(n) for n in cfg.ema_periods),
            notes="Seeded with the SMA of the first n closes, placed at the n-th close.",
        ),
        MethodologyEntry(
            indicator="RSI",
            formula="RSI = 100 − 100/(1+RS), RS = avg gain / avg loss (Wilder smoothing)",
            period=str(cfg.rsi_period),
            notes=(
                f"First averages are simple means of the first {cfg.rsi_period} changes; then "
                f"avg_t = (avg_{{t−1}}·{cfg.rsi_period - 1} + x_t)/{cfg.rsi_period}. avg loss 0 → 100; "
                f"flat prices → 50. Zones: >{cfg.overbought:g} overbought, <{cfg.oversold:g} oversold."
            ),
        ),
        MethodologyEntry(
            indicator="MACD",
            formula=(
                f"line = EMA{cfg.macd_fast} − EMA{cfg.macd_slow}; signal = EMA{cfg.macd_signal}(line); "
                "histogram = line − signal"
            ),
            period=f"{cfg.macd_fast}, {cfg.macd_slow}, {cfg.macd_signal}",
            notes="Signal seeded with the SMA of the first values of the line. Crossovers = sign changes of the histogram.",
        ),
        MethodologyEntry(
            indicator="Historical volatility",
            formula="σ_annual = stdev(ln(C_t/C_{t−1}), ddof=1) × √252 × 100",
            period=", ".join(f"{w}-day rolling" for w in cfg.volatility_windows) + ", full period",
            notes=(
                "252 trading days per year. Volatility regime: 20-day value vs the median of the last "
                f"{cond.HV_MEDIAN_LOOKBACK} daily values (±{cfg.volatility_regime_band_pct:g}% = similar; "
                f"needs {cond.MIN_HV_HISTORY} values)."
            ),
        ),
        MethodologyEntry(
            indicator="Trend",
            formula=(
                f"upward if close > SMA{cfg.trend_window} AND SMA{cfg.trend_short_window} > "
                f"SMA{cfg.trend_window} AND OLS slope of last {cfg.trend_window} closes > 0; "
                "downward if all reversed; otherwise mixed"
            ),
            period=str(cfg.trend_window),
            notes="With fewer bars, SMA5 vs SMA20 and a 20-close slope are used (needs 20 bars).",
        ),
    ]


@register_agent
class TechnicalAgent(BaseAgent[TechnicalInput, TechnicalOutput]):
    name = "technical"
    version = "1.0.0"
    description = (
        "Moving averages, RSI, MACD, historical volatility and trend from validated daily "
        "closes, with predefined conditions and chart data."
    )
    input_model = TechnicalInput
    output_model = TechnicalOutput

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm

    async def _run(self, agent_input: TechnicalInput) -> TechnicalOutput:
        cfg = agent_input.config
        bars = sorted(agent_input.bars, key=lambda b: b.date)
        dedup: dict[date, Any] = {b.date: b for b in bars}
        bars = list(dedup.values())
        n = len(bars)
        dates = [b.date for b in bars]
        close = pd.Series([b.close for b in bars], dtype=float)
        volume = pd.Series(
            [b.volume if b.volume is not None else math.nan for b in bars], dtype=float
        )
        last_date = dates[-1] if dates else None
        last = float(close.iloc[-1]) if n else None
        common = {"as_of": last_date.isoformat() if last_date else None, "valid_closes": n}

        metrics: list[MetricValue] = []
        series: dict[str, pd.Series] = {"close": close, "volume": volume}
        metrics.append(
            _metric("close", last, agent_input.currency, "latest valid close", "1d", common, 1, n)
        )

        sma_latest: dict[int, float | None] = {}
        for p in cfg.sma_periods:
            s = ind.sma(close, p)
            series[f"sma_{p}"] = s
            v = _num(s.iloc[-1]) if n else None
            sma_latest[p] = v
            metrics.append(
                _metric(
                    f"sma_{p}",
                    v,
                    agent_input.currency,
                    f"mean of last {p} closes",
                    f"{p}d",
                    common,
                    p,
                    n,
                )
            )

        ema_latest: dict[int, float | None] = {}
        for p in cfg.ema_periods:
            s = ind.ema(close, p)
            series[f"ema_{p}"] = s
            v = _num(s.iloc[-1]) if n else None
            ema_latest[p] = v
            metrics.append(
                _metric(
                    f"ema_{p}",
                    v,
                    agent_input.currency,
                    f"EMA, alpha = 2/({p}+1), SMA-seeded",
                    f"{p}d",
                    common,
                    p,
                    n,
                )
            )

        rsi = ind.rsi_wilder(close, cfg.rsi_period)
        series["rsi"] = rsi.rsi
        rsi_v = _num(rsi.rsi.iloc[-1]) if n else None
        rsi_metric = _metric(
            f"rsi_{cfg.rsi_period}",
            rsi_v,
            "index (0-100)",
            "100 - 100/(1+RS), Wilder smoothing",
            f"{cfg.rsi_period}d",
            {
                **common,
                "avg_gain": _num(rsi.avg_gain.iloc[-1]) if n else None,
                "avg_loss": _num(rsi.avg_loss.iloc[-1]) if n else None,
            },
            cfg.rsi_period + 1,
            n,
        )
        if rsi.flat_points and rsi_v == 50.0 and rsi_metric.status == "ok":
            rsi_metric.reason = "prices were flat (no gains or losses); RSI set to 50"
        metrics.append(rsi_metric)

        m = ind.macd(close, cfg.macd_fast, cfg.macd_slow, cfg.macd_signal)
        series["macd_line"], series["macd_signal"], series["macd_histogram"] = (
            m["line"],
            m["signal"],
            m["histogram"],
        )
        need_line = cfg.macd_slow
        need_signal = cfg.macd_slow + cfg.macd_signal - 1
        line_v = _num(m["line"].iloc[-1]) if n else None
        sig_v = _num(m["signal"].iloc[-1]) if n else None
        hist_v = _num(m["histogram"].iloc[-1]) if n else None
        macd_period = f"{cfg.macd_fast},{cfg.macd_slow},{cfg.macd_signal}"
        metrics.append(
            _metric(
                "macd_line",
                line_v,
                agent_input.currency,
                f"EMA{cfg.macd_fast} - EMA{cfg.macd_slow}",
                macd_period,
                common,
                need_line,
                n,
            )
        )
        metrics.append(
            _metric(
                "macd_signal",
                sig_v,
                agent_input.currency,
                f"EMA{cfg.macd_signal} of MACD line",
                macd_period,
                common,
                need_signal,
                n,
            )
        )
        metrics.append(
            _metric(
                "macd_histogram",
                hist_v,
                agent_input.currency,
                "MACD line - signal",
                macd_period,
                common,
                need_signal,
                n,
            )
        )

        for w in cfg.volatility_windows:
            s = ind.rolling_volatility(close, w)
            series[f"hv_{w}"] = s
            metrics.append(
                _metric(
                    f"hv_{w}",
                    _num(s.iloc[-1]) if n else None,
                    "% annualised",
                    f"stdev of last {w} daily log returns (ddof=1) x sqrt(252) x 100",
                    f"{w}d",
                    common,
                    w + 1,
                    n,
                )
            )
        hv_full = ind.period_volatility(close) if n else None
        metrics.append(
            _metric(
                "hv_full_period",
                hv_full,
                "% annualised",
                "stdev of all daily log returns (ddof=1) x sqrt(252) x 100",
                "full period",
                common,
                3,
                n,
            )
        )

        trend = ind.classify_trend(close, cfg.trend_window, cfg.trend_short_window) if n else None
        metrics.append(
            _metric(
                "trend_slope",
                trend.slope if trend else None,
                f"{agent_input.currency} per session",
                "OLS slope of the last closes in the trend window",
                f"{trend.window}d" if trend else f"{cfg.trend_window}d",
                {**common, "classification": trend.classification if trend else None},
                20,
                n,
            )
        )

        # --- display window (charts, crossovers, conditions) -------------------------------
        start_pos = 0
        if agent_input.display_from is not None:
            start_pos = next((i for i, d in enumerate(dates) if d >= agent_input.display_from), n)

        def ago(pos: int) -> int:
            return (n - 1) - pos

        macd_x = [c for c in ind.histogram_crossovers(m["histogram"]) if c.position >= start_pos]
        crossovers = [
            CrossoverOut(date=dates[c.position], kind=c.kind, sessions_ago=ago(c.position))
            for c in macd_x
        ]
        last_macd = (
            (crossovers[-1].date, crossovers[-1].kind, crossovers[-1].sessions_ago)
            if crossovers
            else None
        )

        gd_last = None
        markers: list[ChartMarker] = [
            ChartMarker(
                date=dates[c.position],
                kind=f"macd_{c.kind}",
                panel="macd",
                value=_num(m["line"].iloc[c.position]),
                label=f"MACD {'bullish' if c.kind == 'bullish' else 'bearish'} crossover",
            )
            for c in macd_x
        ]
        if "sma_50" in series and "sma_200" in series:
            gd = [
                c
                for c in ind.line_crossovers(series["sma_50"], series["sma_200"])
                if c.position >= start_pos
            ]
            for c in gd:
                kind = "golden_cross" if c.kind == "bullish" else "death_cross"
                markers.append(
                    ChartMarker(
                        date=dates[c.position],
                        kind=kind,
                        panel="price",
                        value=_num(close.iloc[c.position]),
                        label="Golden cross (SMA50 above SMA200)"
                        if kind == "golden_cross"
                        else "Death cross (SMA50 below SMA200)",
                    )
                )
            if gd:
                gd_last = (dates[gd[-1].position], gd[-1].kind, ago(gd[-1].position))

        # --- conditions ---------------------------------------------------------------------
        findings: list[Finding] = []
        if n and last is not None and last_date is not None:
            readings = cond.LatestReadings(
                last_date, last, rsi_v, line_v, sig_v, sma_latest, ema_latest
            )
            for f in (
                cond.rsi_zone(
                    rsi_v if rsi_metric.status == "ok" else None,
                    cfg.overbought,
                    cfg.oversold,
                    cfg.rsi_period,
                ),
                cond.macd_position(line_v, sig_v, last_macd),
                *cond.price_vs_averages(readings),
                cond.golden_death_cross(sma_latest.get(50), sma_latest.get(200), gd_last),
                cond.trend_finding(trend),
            ):
                if f is not None:
                    findings.append(f)
            regime = (
                cond.volatility_regime(series["hv_20"], cfg.volatility_regime_band_pct)
                if "hv_20" in series
                else None
            )
            if (vf := cond.volatility_finding(regime, cfg.volatility_regime_band_pct)) is not None:
                findings.append(vf)
            if regime is not None:
                metrics.append(
                    MetricValue(
                        name="hv_20_median_1y",
                        value=_num(regime.median),
                        unit="% annualised",
                        period=f"last {regime.lookback} sessions",
                        formula="median of daily 20-day HV values",
                        inputs={**common, "regime": regime.regime},
                    )
                )

        gaps = [
            DataGap(field=x.name, reason=x.reason or x.status, impact=f"{x.name} not shown")
            for x in metrics
            if x.status == "insufficient_data"
        ]

        chart = ChartData(
            dates=dates[start_pos:],
            series={k: _series(v.iloc[start_pos:]) for k, v in series.items()},
            markers=markers,
            rsi_bands={"overbought": cfg.overbought, "oversold": cfg.oversold},
            units={
                "close": agent_input.currency,
                "volume": "shares",
                "rsi": "index (0-100)",
                **{k: "% annualised" for k in series if k.startswith("hv_")},
            },
        )

        output = TechnicalOutput(
            agent_name=self.name,
            agent_version=self.version,
            security=agent_input.security,
            analysis_period=agent_input.analysis_period,
            inputs_summary={
                "valid_closes": n,
                "first_date": dates[0].isoformat() if dates else None,
                "last_date": last_date.isoformat() if last_date else None,
                "display_from": dates[start_pos].isoformat() if start_pos < n else None,
                "currency": agent_input.currency,
            },
            metrics=metrics,
            findings=findings,
            data_gaps=gaps,
            provenance=agent_input.provenance,
            status="completed" if not gaps else ("partial" if n else "failed"),
            trend=trend.classification if trend else None,
            macd_crossovers=crossovers,
            chart_data=chart if n else None,
            methodology=methodology(cfg),
            config=cfg,
        )
        if n == 0:
            output.error = "no valid closes"
            output.warnings.append("No valid closing prices were available for this period.")

        narration = await narrate(
            self.llm,
            system=load_prompt("technical"),
            user=(
                "Explain these technical readings in plain language (3-5 sentences), in this style: "
                "'The closing price is above its 20-day SMA… RSI is 72, which falls into the commonly "
                f"used overbought zone.' End with: '{DISCLAIMER_SENTENCE}' Data:\n"
                + _payload(output)
            ),
            allowed_numbers=_allowed(output, cfg),
            template_text=template_text(output),
        )
        output.summary_text = narration.text
        output.llm_used = narration.llm_used
        output.warnings.extend(narration.warnings)
        return output


def _payload(o: TechnicalOutput) -> str:
    return json.dumps(
        {
            "security": o.security.model_dump(mode="json"),
            "as_of": o.inputs_summary.get("last_date"),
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
            "conditions": [{"title": f.title, "detail": f.detail} for f in o.findings],
            "trend": o.trend,
        },
        default=str,
    )


def _allowed(o: TechnicalOutput, cfg: TechnicalConfig) -> list[float | None]:
    nums: list[float | None] = [m.value for m in o.metrics]
    for m in o.metrics:
        nums.extend(v for v in m.inputs.values() if isinstance(v, int | float))
    nums.extend(float(x) for x in (*cfg.sma_periods, *cfg.ema_periods, *cfg.volatility_windows))
    nums.extend(
        float(x)
        for x in (
            cfg.rsi_period,
            cfg.macd_fast,
            cfg.macd_slow,
            cfg.macd_signal,
            cfg.trend_window,
            cfg.trend_short_window,
            cfg.overbought,
            cfg.oversold,
            cfg.volatility_regime_band_pct,
            252,
            100,
            1,
            cond.HV_MEDIAN_LOOKBACK,
        )
    )
    nums.extend(float(c.sessions_ago) for c in o.macd_crossovers)
    nums.extend(float(c.date.year) for c in o.macd_crossovers)
    return nums


def template_text(o: TechnicalOutput) -> str:
    def val(name: str) -> float | None:
        m = o.metric(name)
        return m.value if m and m.status == "ok" else None

    parts: list[str] = []
    for f in o.findings:
        if f.id in ("close_vs_sma_20", "rsi_zone", "macd_position", "trend", "volatility_regime"):
            parts.append(f.title + ".")
    if not parts:
        close = val("close")
        parts.append(
            "There is not enough price history to compute the indicators."
            if close is None
            else "Only a short price history is available, so most indicators could not be computed."
        )
    insufficient = [g.field for g in o.data_gaps]
    if insufficient:
        parts.append("Not available (insufficient history): " + ", ".join(insufficient) + ".")
    parts.append(DISCLAIMER_SENTENCE)
    return " ".join(parts)
