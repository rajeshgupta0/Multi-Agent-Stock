"""Workspace dashboard and compare view. Uses stored data and Python calculations only."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import AppError
from app.core.market_hours import is_stale
from app.core.markets import Exchange
from app.models.market_data import PriceBar
from app.models.security import Security
from app.models.user_data import ReportRow, ResearchTask, WatchlistItem
from app.providers.registry import ProviderRegistry
from app.schemas.securities import SecuritySummary
from app.schemas.user_data import ResearchTaskOut
from app.schemas.workspace import (
    CompareMetric,
    CompareResponse,
    CompareSeries,
    Freshness,
    RecentReport,
    Sparkline,
    WatchlistCard,
    WorkspaceSummary,
)
from app.services import prices

SPARKLINE_BARS = 30
RECENT = 5
FINISHED = ("completed", "partial")

# (agent, metric) shown side by side in the compare view; values come from stored outputs.
COMPARE_METRICS: tuple[tuple[str, str], ...] = (
    ("fundamental", "pe_ratio"),
    ("fundamental", "pb_ratio"),
    ("fundamental", "roe"),
    ("fundamental", "net_margin"),
    ("fundamental", "debt_to_equity"),
    ("technical", "rsi_14"),
    ("risk", "volatility_annualised"),
    ("risk", "max_drawdown_pct"),
    ("risk", "var_95_1d_pct"),
    ("risk", "beta"),
)


# ------------------------------------------------------------------ dashboard


async def _card(db: AsyncSession, item: WatchlistItem, now: datetime) -> WatchlistCard:
    sec = item.security
    rows = (
        (
            await db.execute(
                select(PriceBar)
                .where(
                    PriceBar.security_id == sec.security_id,
                    PriceBar.interval == "1d",
                    PriceBar.price_basis == prices.PRICE_BASIS,
                    PriceBar.close.is_not(None),
                )
                .order_by(PriceBar.trade_date.desc())
                .limit(SPARKLINE_BARS)
            )
        )
        .scalars()
        .all()
    )
    bars = list(reversed(rows))
    summary = SecuritySummary.model_validate(sec)
    if not bars:
        return WatchlistCard(
            item_id=item.id,
            security=summary,
            currency=sec.currency,
            reason="no_stored_prices",
        )
    closes = [float(b.close) for b in bars if b.close is not None]
    last, prev = closes[-1], (closes[-2] if len(closes) > 1 else None)
    change_pct = (last - prev) / prev * 100 if prev else None
    latest = bars[-1]
    return WatchlistCard(
        item_id=item.id,
        security=summary,
        currency=latest.currency,
        last_close=last,
        last_trade_date=latest.trade_date,
        previous_close=prev,
        change_pct=change_pct,
        sparkline=Sparkline(dates=[b.trade_date for b in bars], closes=closes),
        source=latest.source,
        retrieved_at=latest.retrieved_at,
        is_stale=is_stale(Exchange(sec.exchange), latest.retrieved_at, now),
        reason=None if prev is not None else "insufficient_history",
    )


async def summary(
    db: AsyncSession, user_id: uuid.UUID, now: datetime | None = None
) -> WorkspaceSummary:
    now = now or datetime.now(UTC)
    items = (
        (
            await db.execute(
                select(WatchlistItem)
                .where(WatchlistItem.user_id == user_id)
                .options(selectinload(WatchlistItem.security))
                .order_by(WatchlistItem.added_at.desc())
            )
        )
        .scalars()
        .all()
    )
    cards = [await _card(db, i, now) for i in items]

    tasks = (
        (
            await db.execute(
                select(ResearchTask)
                .where(ResearchTask.user_id == user_id)
                .options(selectinload(ResearchTask.security))
                .order_by(ResearchTask.created_at.desc())
                .limit(RECENT)
            )
        )
        .scalars()
        .all()
    )
    reports = (
        (
            await db.execute(
                select(ReportRow)
                .where(ReportRow.user_id == user_id)
                .options(selectinload(ReportRow.task).selectinload(ResearchTask.security))
                .order_by(ReportRow.created_at.desc())
                .limit(RECENT)
            )
        )
        .scalars()
        .all()
    )

    retrieved = [c.retrieved_at for c in cards if c.retrieved_at is not None]
    freshness = Freshness(
        oldest_retrieved_at=min(retrieved) if retrieved else None,
        newest_retrieved_at=max(retrieved) if retrieved else None,
        stale_count=sum(1 for c in cards if c.is_stale),
        missing_count=sum(1 for c in cards if c.last_close is None),
        total=len(cards),
    )
    return WorkspaceSummary(
        generated_at=now,
        watchlist=cards,
        recent_research=[ResearchTaskOut.model_validate(t) for t in tasks],
        recent_reports=[
            RecentReport(
                task_id=r.task_id,
                format=r.format,
                created_at=r.created_at,
                security=SecuritySummary.model_validate(r.task.security),
            )
            for r in reports
        ],
        freshness=freshness,
    )


# ------------------------------------------------------------------ compare


def rebase(series: dict[str, pd.Series]) -> tuple[list[date], dict[str, list[float]]]:
    """Rebase each close series to 100 on the first date where every series has a value,
    keeping only dates common to all series (no forward-filling)."""
    frame = pd.concat(series, axis=1, join="inner").dropna()
    if frame.empty:
        return [], {k: [] for k in series}
    rebased = frame / frame.iloc[0] * 100.0
    return [d.date() if hasattr(d, "date") else d for d in rebased.index], {
        k: [float(v) for v in rebased[k]] for k in series
    }


async def _latest_finished(
    db: AsyncSession, user_id: uuid.UUID, security_id: uuid.UUID
) -> ResearchTask | None:
    return (
        await db.execute(
            select(ResearchTask)
            .where(
                ResearchTask.user_id == user_id,
                ResearchTask.security_id == security_id,
                ResearchTask.status.in_(FINISHED),
            )
            .order_by(ResearchTask.completed_at.desc().nulls_last(), ResearchTask.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _metrics(task: ResearchTask | None) -> list[CompareMetric]:
    outputs: dict[str, Any] = (task.agent_outputs or {}) if task else {}
    rows: list[CompareMetric] = []
    for agent, name in COMPARE_METRICS:
        stored = next(
            (m for m in (outputs.get(agent) or {}).get("metrics", []) if m.get("name") == name),
            None,
        )
        if stored is None:
            rows.append(
                CompareMetric(
                    agent=agent,
                    name=name,
                    value=None,
                    unit=None,
                    reason="no completed research run"
                    if task is None
                    else "not in the stored output",
                )
            )
        else:
            rows.append(
                CompareMetric(
                    agent=agent,
                    name=name,
                    value=stored.get("value"),
                    unit=stored.get("unit"),
                    period=stored.get("period"),
                    reason=stored.get("reason"),
                )
            )
    return rows


async def compare(
    db: AsyncSession,
    registry: ProviderRegistry,
    user_id: uuid.UUID,
    securities: list[Security],
    period: str,
) -> CompareResponse:
    currencies = sorted({s.currency for s in securities})
    if len(currencies) > 1:
        raise AppError(
            422,
            "CURRENCY_MISMATCH",
            "Securities quoted in different currencies cannot be compared side by side. "
            "Pick securities that all trade in the same currency.",
            {f"{s.exchange}:{s.symbol}": s.currency for s in securities},
        )
    closes: dict[str, pd.Series] = {}
    series_out: list[CompareSeries] = []
    for sec in securities:
        key = f"{sec.exchange}:{sec.symbol}"
        resp = await prices.get_prices(db, registry, sec, period=period)
        values = {b.date: (b.adj_close if b.adj_close is not None else b.close) for b in resp.bars}
        s = pd.Series({pd.Timestamp(d): v for d, v in values.items() if v is not None}, dtype=float)
        closes[key] = s.sort_index()
        task = await _latest_finished(db, user_id, sec.security_id)
        series_out.append(
            CompareSeries(
                key=key,
                security=SecuritySummary.model_validate(sec),
                bars=len(s),
                source=resp.provenance.source,
                retrieved_at=resp.provenance.retrieved_at,
                served_from=resp.served_from,
                task_id=task.task_id if task else None,
                task_period=task.analysis_period if task else None,
                task_completed_at=task.completed_at if task else None,
                metrics=_metrics(task),
                reason=None if len(s) else "no price data for this period",
            )
        )
    dates, rebased = rebase(closes)
    for s_out in series_out:
        s_out.rebased = rebased.get(s_out.key, [])
        s_out.period_change_pct = (s_out.rebased[-1] - 100.0) if s_out.rebased else None
    return CompareResponse(
        currency=currencies[0],
        period=period,
        dates=dates,
        series=series_out,
        price_basis="adjusted close where available, else close",
        note=None
        if dates
        else "The selected securities have no trading dates in common for this period.",
    )
