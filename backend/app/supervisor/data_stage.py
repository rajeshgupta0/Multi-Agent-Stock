"""Data stage: runs before the graph, using the Module 2 services only.

It warms the shared price, profile and statement stores, so the three parallel agents read
stored rows instead of each calling the providers, and it records which rows the run used.
It stops the task only when there is neither usable price data nor statements AND a retry could
not change that; a provider outage is left to the Supervisor's own retries.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.runtime import RunnerDeps
from app.models.market_data import CompanyProfileRow, FinancialStatementRow
from app.models.security import Security
from app.schemas.market_data import PriceResponse
from app.services import agent_inputs, prices, research_inputs

from .errors import classify_exception

logger = structlog.get_logger("app.supervisor")

NO_DATA = "No usable price data and no financial statements for this security."


@dataclass
class DataStageResult:
    usable: bool = True
    issues: list[str] = field(default_factory=list)
    snapshot: dict[str, Any] = field(default_factory=dict)
    company_profile: dict[str, Any] | None = None


def _price_ref(history: PriceResponse) -> dict[str, Any]:
    p = history.provenance
    return {
        "security_id": str(history.security.security_id),
        "interval": history.interval,
        "start": history.start.isoformat(),
        "end": history.end.isoformat(),
        "bars": len(history.bars),
        "source": p.source,
        "retrieved_at": p.retrieved_at.isoformat() if p.retrieved_at else None,
    }


async def _references(db: AsyncSession, security: Security, out: DataStageResult) -> None:
    rows = await db.execute(
        select(FinancialStatementRow.id).where(
            FinancialStatementRow.security_id == security.security_id
        )
    )
    out.snapshot["statement_ids"] = [str(r) for r in rows.scalars().all()]
    row = await db.get(CompanyProfileRow, security.security_id)
    # One source per profile: the provider's profile, else the exchange listing.
    out.company_profile = {
        "sector": row.sector if row else security.sector,
        "industry": row.industry if row else security.industry,
        "country": row.country if row else None,
        "website": row.website if row else None,
        "description": row.description if row else None,
        "source": row.source if row else security.source,
        "retrieved_at": (row.retrieved_at if row else security.retrieved_at).isoformat(),
    }


async def collect_data(deps: RunnerDeps, security: Security, period: str) -> DataStageResult:
    out = DataStageResult()
    has_prices = has_statements = outage = False

    async def attempt(name: str, fn: Callable[[AsyncSession], Awaitable[None]]) -> None:
        nonlocal outage
        try:  # own session: one source failing must not affect the others
            async with deps.session_factory() as db:
                await fn(db)
        except Exception as exc:
            error = classify_exception(exc, name)
            outage = outage or error.kind == "transient"
            out.issues.append(f"{name}: {error.message}")
            logger.warning("research_data_failed", part=name, error=error.message)

    async def load_prices(db: AsyncSession) -> None:
        nonlocal has_prices
        # The longer window first: it covers the requested one, so there is one provider call.
        warmup = await prices.get_prices(
            db,
            deps.registry,
            security,
            period=research_inputs.WARMUP_PERIOD[period],
        )
        history = await prices.get_prices(db, deps.registry, security, period=period)
        out.snapshot["prices_warmup"] = _price_ref(warmup)
        out.snapshot["prices"] = _price_ref(history)
        has_prices = any(b.close is not None and b.close > 0 for b in history.bars)

    async def load_statements(db: AsyncSession) -> None:
        nonlocal has_statements
        company = await agent_inputs.company_fundamentals(db, deps.registry, security)
        has_statements = research_inputs.statements_usable(company)

    async def references(db: AsyncSession) -> None:
        await _references(db, security, out)

    await attempt("prices", load_prices)
    await attempt("statements", load_statements)
    await attempt("references", references)
    out.usable = has_prices or has_statements or outage
    return out
