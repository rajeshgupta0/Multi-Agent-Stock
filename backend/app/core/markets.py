"""Exchanges supported by StockSage and their fixed attributes (CLAUDE.md rule 9)."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated

from pydantic import BeforeValidator, StringConstraints


class Exchange(StrEnum):
    NSE = "NSE"
    BSE = "BSE"
    NYSE = "NYSE"
    NASDAQ = "NASDAQ"


EXCHANGES: tuple[str, ...] = tuple(e.value for e in Exchange)

CURRENCY_BY_EXCHANGE: dict[Exchange, str] = {
    Exchange.NSE: "INR",
    Exchange.BSE: "INR",
    Exchange.NYSE: "USD",
    Exchange.NASDAQ: "USD",
}

COUNTRY_BY_EXCHANGE: dict[Exchange, str] = {
    Exchange.NSE: "IN",
    Exchange.BSE: "IN",
    Exchange.NYSE: "US",
    Exchange.NASDAQ: "US",
}

INDIAN_EXCHANGES = frozenset({Exchange.NSE, Exchange.BSE})
US_EXCHANGES = frozenset({Exchange.NYSE, Exchange.NASDAQ})

ANALYSIS_PERIODS: tuple[str, ...] = ("1M", "3M", "6M", "1Y", "3Y", "5Y")
PRICE_INTERVALS: tuple[str, ...] = ("1d", "1wk", "1mo")
THEMES: tuple[str, ...] = ("light", "dark", "system")
RESEARCH_STATUSES: tuple[str, ...] = ("queued", "running", "completed", "partial", "failed")
AGENT_NAMES: tuple[str, ...] = ("fundamental", "technical", "news", "risk")

DEFAULT_PREFERRED_MARKETS: tuple[str, ...] = ("NSE", "BSE")
DEFAULT_ANALYSIS_PERIOD = "1Y"
DEFAULT_PRICE_INTERVAL = "1d"


def sql_in_list(values: tuple[str, ...]) -> str:
    """Render a constant tuple as a SQL IN-list for CHECK constraints (constants only)."""
    return ", ".join(f"'{v}'" for v in values)


# ------------------------------------------------------------------ input validation

# Ticker symbols accepted anywhere in the API (after trimming and upper-casing).
SYMBOL_REGEX = r"^[A-Z0-9.&-]{1,20}$"
_SYMBOL = re.compile(SYMBOL_REGEX)


def normalize_symbol(value: object) -> object:
    """Trim and upper-case so 'infy ' validates as 'INFY'. Non-strings pass through to fail."""
    return value.strip().upper() if isinstance(value, str) else value


def is_valid_symbol(value: str) -> bool:
    return bool(_SYMBOL.fullmatch(value))


# Use as a field / parameter type: `symbol: Symbol`.
Symbol = Annotated[str, BeforeValidator(normalize_symbol), StringConstraints(pattern=SYMBOL_REGEX)]
