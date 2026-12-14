"""Company search: local `securities` table first (ticker and name, ranked), then providers.

Ranking (lower is better):
  0 exact ticker  >  1 ticker prefix  >  2 name prefix  >  3 fuzzy name (pg_trgm)
Ties: higher trigram similarity, then shorter ticker, then ticker, then exchange.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import structlog
from sqlalchemy import Float, case, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.markets import COUNTRY_BY_EXCHANGE, Exchange
from app.models.security import Security
from app.providers.base import (
    ProviderNoDataError,
    ProviderNotSupportedError,
    ProviderUnavailableError,
    SecurityMatch,
)
from app.providers.registry import ProviderRegistry
from app.schemas.securities import SearchResponse, SecurityMatchOut

logger = structlog.get_logger(__name__)

MAX_RESULTS = 10
QUERY_MAX_LENGTH = 100
_SUFFIX_EXCHANGE = {".NS": Exchange.NSE, ".BO": Exchange.BSE}
_MATCH_TYPES = ("exact_symbol", "symbol_prefix", "name_prefix", "fuzzy_name")


@dataclass(frozen=True)
class NormalisedQuery:
    text: str  # trimmed, single-spaced, as typed (for name matching)
    ticker: str  # uppercased, provider suffix stripped
    implied_exchange: Exchange | None  # from a ".NS"/".BO" suffix


def normalise_query(raw: str) -> NormalisedQuery:
    text = re.sub(r"\s+", " ", raw.strip())
    ticker = text.upper()
    implied: Exchange | None = None
    for suffix, exchange in _SUFFIX_EXCHANGE.items():
        if ticker.endswith(suffix) and len(ticker) > len(suffix):
            ticker, implied = ticker[: -len(suffix)], exchange
            text = text[: -len(suffix)]
            break
    return NormalisedQuery(text=text, ticker=ticker, implied_exchange=implied)


def no_match_message(query: str) -> str:
    return f"No company found for '{query}'. Check the spelling or try the ticker symbol."


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def search_local(
    db: AsyncSession, q: NormalisedQuery, exchanges: frozenset[Exchange]
) -> list[SecurityMatchOut]:
    ticker_prefix = _escape_like(q.ticker) + "%"
    name_prefix = _escape_like(q.text) + "%"
    similarity = cast(func.similarity(Security.name, q.text), Float)
    word_sim = cast(func.word_similarity(q.text, Security.name), Float)
    rank = case(
        (Security.symbol == q.ticker, 0),
        (Security.symbol.like(ticker_prefix, escape="\\"), 1),
        (Security.name.ilike(name_prefix, escape="\\"), 2),
        else_=3,
    )
    stmt = (
        select(Security, rank.label("rank"), func.greatest(similarity, word_sim).label("score"))
        .where(
            Security.is_active.is_(True),
            Security.exchange.in_([e.value for e in exchanges]),
            or_(
                Security.symbol == q.ticker,
                Security.symbol.like(ticker_prefix, escape="\\"),
                Security.name.ilike(name_prefix, escape="\\"),
                Security.name.op("%")(q.text),  # trigram similarity >= pg_trgm.similarity_threshold
                literal(q.text).op("<%")(Security.name),  # word similarity threshold
            ),
        )
        .order_by(
            rank,
            func.greatest(similarity, word_sim).desc(),
            func.length(Security.symbol),
            Security.symbol,
            Security.exchange,
        )
        .limit(MAX_RESULTS)
    )
    rows = (await db.execute(stmt)).all()
    return [
        SecurityMatchOut(
            security_id=sec.security_id,
            symbol=sec.symbol,
            name=sec.name,
            exchange=Exchange(sec.exchange),
            currency=sec.currency,
            sector=sec.sector,
            match_type=_MATCH_TYPES[int(r)],
            source=sec.source,
        )
        for sec, r, _score in rows
    ]


async def upsert_provider_matches(
    db: AsyncSession, matches: list[SecurityMatch], source: str, source_url: str | None
) -> dict[tuple[str, Exchange], Security]:
    """Store provider matches in the shared securities table so they get a security_id.
    Existing rows (e.g. from official listing files) are left untouched."""
    from datetime import UTC, datetime

    if not matches:
        return {}
    now = datetime.now(UTC)
    values = [
        {
            "symbol": m.symbol,
            "exchange": m.exchange.value,
            "provider_symbol": m.provider_symbol,
            "name": m.name,
            "currency": m.currency,
            "country": COUNTRY_BY_EXCHANGE[m.exchange],
            "sector": m.sector,
            "industry": m.industry,
            "isin": m.isin,
            "source": source,
            "source_url": source_url,
            "retrieved_at": now,
        }
        for m in {(m.symbol, m.exchange): m for m in matches}.values()
    ]
    await db.execute(
        insert(Security)
        .values(values)
        .on_conflict_do_nothing(constraint="uq_securities_symbol_exchange")
    )
    await db.commit()
    keys = [(v["symbol"], v["exchange"]) for v in values]
    result = await db.execute(
        select(Security).where(
            or_(*[(Security.symbol == s) & (Security.exchange == e) for s, e in keys])
        )
    )
    return {(s.symbol, Exchange(s.exchange)): s for s in result.scalars()}


async def search_securities(
    db: AsyncSession,
    registry: ProviderRegistry,
    raw_query: str,
    exchanges: frozenset[Exchange],
) -> SearchResponse:
    start = time.perf_counter()
    q = normalise_query(raw_query)
    if not q.text:
        raise AppError(422, "VALIDATION_ERROR", "Search query must not be empty")
    if q.implied_exchange is not None and q.implied_exchange in exchanges:
        exchanges = frozenset({q.implied_exchange})

    results = await search_local(db, q, exchanges)

    if not results:
        try:
            provided = await registry.search(q.text, exchanges)
        except ProviderUnavailableError as exc:
            raise AppError(
                503,
                "PROVIDER_UNAVAILABLE",
                "Market data providers are unavailable right now. Please try again shortly.",
                details={"providers": exc.provider.split(",")},
            ) from exc
        except (ProviderNoDataError, ProviderNotSupportedError):
            provided = None
        if provided is not None and provided.data:
            stored = await upsert_provider_matches(
                db, provided.data, provided.provenance.source, provided.provenance.source_url
            )
            for m in provided.data[:MAX_RESULTS]:
                sec = stored.get((m.symbol, m.exchange))
                results.append(
                    SecurityMatchOut(
                        security_id=sec.security_id if sec else None,
                        symbol=m.symbol,
                        name=m.name,
                        exchange=m.exchange,
                        currency=m.currency,
                        sector=m.sector,
                        match_type="provider",
                        source=provided.provenance.source,
                    )
                )

    took_ms = round((time.perf_counter() - start) * 1000, 1)
    logger.info("security_search", results=len(results), took_ms=took_ms)
    return SearchResponse(
        query=raw_query,
        results=results,
        took_ms=took_ms,
        message=None if results else no_match_message(raw_query.strip()),
    )


async def get_security(db: AsyncSession, symbol: str, exchange: Exchange) -> Security | None:
    result = await db.execute(
        select(Security).where(
            Security.symbol == normalise_query(symbol).ticker, Security.exchange == exchange.value
        )
    )
    return result.scalar_one_or_none()


async def resolve_security(
    db: AsyncSession, registry: ProviderRegistry, symbol: str, exchange: Exchange
) -> Security:
    """Find a security by symbol+exchange locally, else ask providers and store it."""
    found = await get_security(db, symbol, exchange)
    if found is not None:
        return found
    ticker = normalise_query(symbol).ticker
    try:
        provided = await registry.search(ticker, frozenset({exchange}))
    except ProviderUnavailableError as exc:
        raise AppError(
            503, "PROVIDER_UNAVAILABLE", "Market data providers are unavailable right now."
        ) from exc
    except (ProviderNoDataError, ProviderNotSupportedError):
        provided = None
    exact = [m for m in (provided.data if provided else []) if m.symbol == ticker]
    if provided is not None and exact:
        stored = await upsert_provider_matches(
            db, exact[:1], provided.provenance.source, provided.provenance.source_url
        )
        sec = stored.get((ticker, exchange))
        if sec is not None:
            return sec
    raise AppError(
        404, "SECURITY_NOT_FOUND", f"No listed security {ticker} found on {exchange.value}"
    )
