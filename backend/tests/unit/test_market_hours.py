from datetime import UTC, datetime

from app.core.market_hours import is_stale, local_today, next_market_close
from app.core.markets import Exchange


def test_nse_next_close_same_day_before_close() -> None:
    # 2026-01-06 (Tue) 09:00 IST = 03:30 UTC → closes 15:30 IST = 10:00 UTC same day.
    assert next_market_close(Exchange.NSE, datetime(2026, 1, 6, 3, 30, tzinfo=UTC)) == datetime(
        2026, 1, 6, 10, 0, tzinfo=UTC
    )


def test_after_friday_close_rolls_to_monday() -> None:
    # 2026-01-09 is a Friday; 17:00 New York = 22:00 UTC → next close Monday 16:00 ET = 21:00 UTC.
    assert next_market_close(Exchange.NASDAQ, datetime(2026, 1, 9, 22, 0, tzinfo=UTC)) == datetime(
        2026, 1, 12, 21, 0, tzinfo=UTC
    )


def test_is_stale() -> None:
    retrieved = datetime(2026, 1, 6, 3, 30, tzinfo=UTC)  # before NSE close
    assert not is_stale(Exchange.NSE, retrieved, datetime(2026, 1, 6, 9, 59, tzinfo=UTC))
    assert is_stale(Exchange.NSE, retrieved, datetime(2026, 1, 6, 10, 0, tzinfo=UTC))
    # Retrieved on Saturday: fresh all weekend, stale after Monday's close.
    saturday = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    assert not is_stale(Exchange.NYSE, saturday, datetime(2026, 1, 12, 20, 0, tzinfo=UTC))
    assert is_stale(Exchange.NYSE, saturday, datetime(2026, 1, 12, 21, 0, tzinfo=UTC))


def test_local_today() -> None:
    late_utc = datetime(2026, 1, 5, 20, 0, tzinfo=UTC)  # already Jan 6 in India
    assert local_today(Exchange.NSE, late_utc).isoformat() == "2026-01-06"
    assert local_today(Exchange.NYSE, late_utc).isoformat() == "2026-01-05"
