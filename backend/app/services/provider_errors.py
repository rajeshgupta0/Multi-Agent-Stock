"""One place for the message a user sees when every data provider failed."""

from __future__ import annotations

from typing import Any

from app.core.errors import AppError

# yfinance raises YFRateLimitError; the HTTP providers report "HTTP 429".
_RATE_LIMIT_MARKS = ("HTTP 429", "RateLimit")


def is_rate_limited(reason: str | None) -> bool:
    return any(mark in (reason or "") for mark in _RATE_LIMIT_MARKS)


def provider_failure(what: str, reason: str | None, details: Any = None) -> AppError:
    """`what` is a plural noun phrase, e.g. "Price data providers"."""
    if is_rate_limited(reason):
        return AppError(
            503,
            "PROVIDER_BUSY",
            "The data provider is busy (too many requests). Please try again in a few minutes.",
            details,
            headers={"Retry-After": "120"},
        )
    return AppError(
        503,
        "PROVIDER_UNAVAILABLE",
        f"{what} are unavailable right now. Please try again shortly.",
        details,
        headers={"Retry-After": "60"},
    )
