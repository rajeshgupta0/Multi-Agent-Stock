"""Watchlist, preferences and research history.

Every function takes the authenticated user's id and filters by it. A row owned by another
user is reported as "not found" (404), never "forbidden", so its existence is not leaked.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import AppError
from app.core.markets import DEFAULT_ANALYSIS_PERIOD, DEFAULT_PREFERRED_MARKETS
from app.models.security import Security
from app.models.user_data import ResearchTask, SavedStock, UserPreferences
from app.schemas.user_data import PreferencesIn


def _not_found(what: str) -> AppError:
    return AppError(404, "NOT_FOUND", f"{what} not found")


# ------------------------------------------------------------------ watchlist


async def list_watchlist(db: AsyncSession, user_id: uuid.UUID) -> list[SavedStock]:
    result = await db.execute(
        select(SavedStock)
        .where(SavedStock.user_id == user_id)
        .options(selectinload(SavedStock.security))
        .order_by(SavedStock.added_at.desc(), SavedStock.id)
    )
    return list(result.scalars().all())


async def get_watchlist_item(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID
) -> SavedStock:
    result = await db.execute(
        select(SavedStock)
        .where(SavedStock.id == item_id, SavedStock.user_id == user_id)
        .options(selectinload(SavedStock.security))
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise _not_found("Watchlist item")
    return item


async def add_to_watchlist(
    db: AsyncSession, user_id: uuid.UUID, security: Security, note: str | None
) -> SavedStock:
    existing = await db.execute(
        select(SavedStock.id).where(
            SavedStock.user_id == user_id, SavedStock.security_id == security.security_id
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise _already_in_watchlist(security)
    item = SavedStock(user_id=user_id, security_id=security.security_id, note=note)
    db.add(item)
    try:
        await db.commit()
    except IntegrityError as exc:  # concurrent add of the same security
        await db.rollback()
        raise _already_in_watchlist(security) from exc
    return await get_watchlist_item(db, user_id, item.id)


def _already_in_watchlist(security: Security) -> AppError:
    return AppError(
        409,
        "ALREADY_IN_WATCHLIST",
        f"{security.symbol} ({security.exchange}) is already in your watchlist",
    )


async def update_watchlist_note(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID, note: str | None
) -> SavedStock:
    item = await get_watchlist_item(db, user_id, item_id)
    item.note = note
    await db.commit()
    return await get_watchlist_item(db, user_id, item_id)


async def remove_from_watchlist(db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID) -> None:
    result = await db.execute(
        delete(SavedStock)
        .where(SavedStock.id == item_id, SavedStock.user_id == user_id)
        .returning(SavedStock.id)
    )
    if result.scalar_one_or_none() is None:
        raise _not_found("Watchlist item")
    await db.commit()


# ------------------------------------------------------------------ preferences


async def get_or_create_preferences(db: AsyncSession, user_id: uuid.UUID) -> UserPreferences:
    prefs = await db.get(UserPreferences, user_id)
    if prefs is not None:
        return prefs
    prefs = UserPreferences(
        user_id=user_id,
        preferred_markets=list(DEFAULT_PREFERRED_MARKETS),
        default_exchange=None,
        analysis_period=DEFAULT_ANALYSIS_PERIOD,
        price_interval="1d",
        theme=None,
    )
    db.add(prefs)
    try:
        await db.commit()
    except IntegrityError:  # created concurrently by another request
        await db.rollback()
        existing = await db.get(UserPreferences, user_id)
        if existing is None:
            raise
        return existing
    await db.refresh(prefs)
    return prefs


async def update_preferences(
    db: AsyncSession, user_id: uuid.UUID, data: PreferencesIn
) -> UserPreferences:
    prefs = await get_or_create_preferences(db, user_id)
    prefs.preferred_markets = [e.value for e in data.preferred_markets]
    prefs.default_exchange = data.default_exchange.value if data.default_exchange else None
    prefs.analysis_period = data.analysis_period
    prefs.price_interval = data.price_interval
    prefs.theme = data.theme
    if prefs.onboarded_at is None:
        prefs.onboarded_at = func.now()
    await db.commit()
    await db.refresh(prefs)
    return prefs


# ------------------------------------------------------------------ research history


async def list_research(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    page: int,
    size: int,
    symbol: str | None = None,
    q: str | None = None,
    status: str | None = None,
    exchange: str | None = None,
) -> tuple[list[ResearchTask], int]:
    """`q` matches part of the company name or ticker; `symbol` is an exact ticker."""
    conditions = [ResearchTask.user_id == user_id]
    if q and q.strip():
        term = q.strip()
        conditions.append(
            or_(
                Security.symbol.icontains(term, autoescape=True),
                Security.name.icontains(term, autoescape=True),
            )
        )
    if status:
        conditions.append(ResearchTask.status == status)
    if exchange:
        conditions.append(Security.exchange == exchange)
    if symbol:
        conditions.append(Security.symbol == symbol.strip().upper())

    base = (
        select(ResearchTask)
        .join(Security, Security.security_id == ResearchTask.security_id)
        .where(*conditions)
    )
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    result = await db.execute(
        base.options(selectinload(ResearchTask.security))
        .order_by(ResearchTask.created_at.desc(), ResearchTask.task_id)
        .offset((page - 1) * size)
        .limit(size)
    )
    return list(result.scalars().all()), int(total)


async def get_research(db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID) -> ResearchTask:
    result = await db.execute(
        select(ResearchTask)
        .where(ResearchTask.task_id == task_id, ResearchTask.user_id == user_id)
        .options(selectinload(ResearchTask.security))
    )
    task = result.scalar_one_or_none()
    if task is None:
        raise _not_found("Research task")
    return task


async def delete_research(db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID) -> None:
    result = await db.execute(
        delete(ResearchTask)
        .where(ResearchTask.task_id == task_id, ResearchTask.user_id == user_id)
        .returning(ResearchTask.task_id)
    )
    if result.scalar_one_or_none() is None:
        raise _not_found("Research task")
    await db.commit()
