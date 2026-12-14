"""Market-aware freshness: stored data is fresh until the next regular market close.

Only weekends are modelled; exchange holidays are not. On a holiday the "close" still counts,
which causes at most one extra refetch, never stale data.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.markets import Exchange

MARKET_TZ: dict[Exchange, str] = {
    Exchange.NSE: "Asia/Kolkata",
    Exchange.BSE: "Asia/Kolkata",
    Exchange.NYSE: "America/New_York",
    Exchange.NASDAQ: "America/New_York",
}

# Regular-session close in exchange-local time.
MARKET_CLOSE: dict[Exchange, time] = {
    Exchange.NSE: time(15, 30),
    Exchange.BSE: time(15, 30),
    Exchange.NYSE: time(16, 0),
    Exchange.NASDAQ: time(16, 0),
}


def market_tz(exchange: Exchange) -> ZoneInfo:
    return ZoneInfo(MARKET_TZ[exchange])


def local_today(exchange: Exchange, now: datetime) -> date:
    return now.astimezone(market_tz(exchange)).date()


def next_market_close(exchange: Exchange, after: datetime) -> datetime:
    """First weekday regular close strictly after `after` (returned in UTC)."""
    tz = market_tz(exchange)
    local = after.astimezone(tz)
    day = local.date()
    for _ in range(8):
        if day.weekday() < 5:
            close = datetime.combine(day, MARKET_CLOSE[exchange], tzinfo=tz)
            if close > local:
                return close.astimezone(UTC)
        day += timedelta(days=1)
    raise RuntimeError("unreachable: a weekday occurs within 8 days")


def is_stale(exchange: Exchange, retrieved_at: datetime, now: datetime) -> bool:
    """Data retrieved at `retrieved_at` is stale once the next market close has passed."""
    return now >= next_market_close(exchange, retrieved_at)
