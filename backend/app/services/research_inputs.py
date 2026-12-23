"""Build agent inputs from stored/validated data (Module 2 services). Shared by the single-agent
endpoints and the agent runners. These functions touch the database and providers;
the agents themselves are pure computation (plus the optional LLM)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.schemas import Provenance
from app.agents.fundamental.calculations import statement_currency
from app.agents.fundamental.schemas import CompanyFundamentals, FundamentalInput, FxConversion
from app.agents.risk.schemas import BenchmarkSeries, RiskBar
from app.agents.technical.schemas import Bar, TechnicalConfig, TechnicalInput
from app.core.markets import Exchange
from app.models.security import Security
from app.providers.registry import ProviderRegistry
from app.schemas.market_data import PriceResponse
from app.services import agent_inputs, prices, risk_inputs
from app.services import fx as fx_rates

Period = Literal["1M", "3M", "6M", "1Y", "3Y", "5Y"]
# Indicators need warm-up history (SMA200, 1-year volatility median), so short periods are
# computed on 3 years of closes and then displayed for the requested period only.
WARMUP_PERIOD: dict[str, str] = {
    "1M": "3Y",
    "3M": "3Y",
    "6M": "3Y",
    "1Y": "3Y",
    "3Y": "3Y",
    "5Y": "5Y",
}
BLOCKING_FLAGS = frozenset({"missing_close", "non_positive_price"})


def price_provenance(history: PriceResponse) -> list[Provenance]:
    if history.provenance.source and history.provenance.retrieved_at:
        return [
            Provenance(
                source=history.provenance.source,
                source_url=history.provenance.source_url,
                retrieved_at=history.provenance.retrieved_at,
                as_of_date=history.freshness.last_trade_date,
            )
        ]
    return []


async def statement_fx(
    registry: ProviderRegistry, company: CompanyFundamentals
) -> tuple[FxConversion | None, Provenance | None]:
    """A sourced rate, only when the statements and the price use different currencies."""
    statements, price = statement_currency(company), company.latest_price
    if statements is None or price.date is None or statements == price.currency.upper():
        return None, None
    found = await fx_rates.fetch_rate(registry, statements, price.currency.upper(), price.date)
    return found or (None, None)


async def fundamental_input(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    period: Period,
    peers: list[tuple[str, str]] | None = None,
    fx: FxConversion | None = None,
) -> tuple[FundamentalInput, CompanyFundamentals, list[CompanyFundamentals]]:
    company = await agent_inputs.company_fundamentals(db, registry, security)
    industry = company.profile.industry if company.profile else None
    peer_securities, basis = await agent_inputs.find_peers(db, security, industry, peers)
    peer_data = [await agent_inputs.company_fundamentals(db, registry, p) for p in peer_securities]
    if fx is None:
        fx, source = await statement_fx(registry, company)
        if source is not None:
            company.provenance.append(source)
    agent_input = FundamentalInput(
        **company.model_dump(),
        analysis_period=period,
        peers=[p.model_dump() for p in peer_data],  # type: ignore[misc]
        peer_basis=basis,
        fx=fx,
    )
    return agent_input, company, peer_data


async def technical_input(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    period: Period,
    config: TechnicalConfig | None = None,
) -> tuple[TechnicalInput, PriceResponse]:
    history = await prices.get_prices(db, registry, security, period=WARMUP_PERIOD[period])
    display_from, _end = prices.period_range(
        Exchange(security.exchange), period, agent_inputs.now_utc()
    )
    bars = [
        Bar(date=b.date, open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume)
        for b in history.bars
        if b.close is not None and b.close > 0 and not (BLOCKING_FLAGS & set(b.flags))
    ]
    agent_input = TechnicalInput(
        security=agent_inputs.security_ref(security),
        analysis_period=period,
        bars=bars,
        config=config or TechnicalConfig(),
        display_from=display_from,
        currency=history.currency,
        provenance=price_provenance(history),
    )
    return agent_input, history


@dataclass
class RiskPriceData:
    history: PriceResponse
    bars: list[RiskBar]
    benchmark: BenchmarkSeries | None
    benchmark_reason: str | None


async def risk_price_data(
    db: AsyncSession, registry: ProviderRegistry, security: Security, period: Period
) -> RiskPriceData:
    history = await prices.get_prices(db, registry, security, period=period)
    bars = [
        RiskBar(
            date=b.date,
            close=b.close,
            adj_close=b.adj_close if b.adj_close and b.adj_close > 0 else None,
        )
        for b in history.bars
        if b.close is not None and b.close > 0 and not (BLOCKING_FLAGS & set(b.flags))
    ]
    benchmark, reason = None, None
    if bars:
        benchmark, reason = await risk_inputs.fetch_benchmark(
            registry, Exchange(security.exchange), bars[0].date, bars[-1].date
        )
    else:
        reason = "no price history to compare with"
    return RiskPriceData(history, bars, benchmark, reason)


def statements_usable(company: CompanyFundamentals | None) -> bool:
    if company is None:
        return False
    sets = (
        company.income_annual,
        company.income_quarterly,
        company.balance_annual,
        company.balance_quarterly,
        company.cashflow_annual,
        company.cashflow_quarterly,
    )
    return any(s.available and s.periods for s in sets)
