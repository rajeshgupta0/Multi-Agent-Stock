"""Parsers for official exchange listing files, and an upsert into `securities`.

Files are read from disk (backend/data/listings/); nothing is hardcoded. See
docs/data-sources.md for where to download each file.

| File                    | Publisher       | Exchange(s)          |
| ----------------------- | --------------- | -------------------- |
| EQUITY_L.csv            | NSE             | NSE                  |
| bse_scrips.csv / .json  | BSE             | BSE                  |
| nasdaqlisted.txt        | Nasdaq Trader   | NASDAQ               |
| otherlisted.txt         | Nasdaq Trader   | NYSE (code "N" only) |
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.markets import COUNTRY_BY_EXCHANGE, CURRENCY_BY_EXCHANGE, Exchange
from app.models.security import Security
from app.providers.yfinance_provider import to_provider_symbol

SOURCE_URLS = {
    "nse_equity_list": "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "bse_scrip_list": "https://www.bseindia.com/corporates/List_Scrips.html",
    "nasdaqtrader_nasdaqlisted": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
    "nasdaqtrader_otherlisted": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
}


@dataclass(frozen=True)
class ListingRow:
    symbol: str
    exchange: Exchange
    name: str
    isin: str | None = None
    industry: str | None = None


@dataclass(frozen=True)
class ListingFile:
    source: str
    path: Path
    rows: list[ListingRow]
    retrieved_at: datetime
    source_url: str | None


# ------------------------------------------------------------------ helpers


def _norm_header(h: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", h.strip().upper()).strip("_")


def _pick(row: dict[str, str], *names: str) -> str | None:
    for n in names:
        value = row.get(n)
        if value is not None and value.strip():
            return value.strip()
    return None


def _read_csv(path: Path, delimiter: str = ",") -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter=delimiter)
        try:
            header = [_norm_header(h) for h in next(reader)]
        except StopIteration:
            return []
        return [dict(zip(header, r, strict=False)) for r in reader if r]


_US_NAME_SUFFIX = re.compile(
    r"\s*(-\s*)?(Common Stock|Ordinary Shares?|Class [A-Z] (Common Stock|Ordinary Shares?))\s*$",
    re.IGNORECASE,
)


def _clean_us_name(name: str) -> str:
    # "Apple Inc. - Common Stock" -> "Apple Inc."
    return _US_NAME_SUFFIX.sub("", name).strip(" -") or name.strip()


def read_metadata(path: Path) -> tuple[datetime, str | None]:
    """retrieved_at / source_url from `<file>.meta.json`, else the file's mtime (UTC)."""
    meta_path = path.with_name(path.name + ".meta.json")
    if meta_path.exists():
        meta: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
        retrieved = datetime.fromisoformat(str(meta["retrieved_at"]))
        if retrieved.tzinfo is None:
            raise ValueError(f"{meta_path}: retrieved_at must include a UTC offset")
        return retrieved.astimezone(UTC), meta.get("source_url")
    return datetime.fromtimestamp(path.stat().st_mtime, UTC), None


# ------------------------------------------------------------------ parsers


def parse_nse_equity_list(path: Path) -> list[ListingRow]:
    rows = []
    for r in _read_csv(path):
        symbol, name = _pick(r, "SYMBOL"), _pick(r, "NAME_OF_COMPANY")
        if symbol and name:
            rows.append(
                ListingRow(symbol.upper(), Exchange.NSE, name, isin=_pick(r, "ISIN_NUMBER"))
            )
    return rows


def parse_bse_scrips(path: Path) -> list[ListingRow]:
    """BSE 'List of Scrips' — the CSV download or the JSON the same page loads."""
    records: list[dict[str, str]]
    if path.suffix.lower() == ".json":
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        items = raw if isinstance(raw, list) else raw.get("Table", [])
        records = [{_norm_header(k): str(v) for k, v in item.items()} for item in items]
    else:
        records = _read_csv(path)
    rows = []
    for r in records:
        status = (_pick(r, "STATUS") or "Active").lower()
        symbol = _pick(r, "SECURITY_ID", "SCRIP_ID")
        name = _pick(r, "ISSUER_NAME", "SECURITY_NAME", "SCRIP_NAME")
        instrument = (_pick(r, "INSTRUMENT", "SEGMENT") or "Equity").lower()
        if not symbol or not name or status != "active" or "equity" not in instrument:
            continue
        rows.append(
            ListingRow(
                symbol.upper(),
                Exchange.BSE,
                name,
                isin=_pick(r, "ISIN_NO", "ISIN_NUMBER"),
                industry=_pick(r, "INDUSTRY", "INDUSTRY_NEW_NAME"),
            )
        )
    return rows


def _nasdaqtrader_rows(path: Path) -> list[dict[str, str]]:
    # Pipe-delimited; the last line is "File Creation Time: ..." and must be skipped.
    return [r for r in _read_csv(path, "|") if not next(iter(r.values()), "").startswith("File")]


def parse_nasdaq_listed(path: Path) -> list[ListingRow]:
    rows = []
    for r in _nasdaqtrader_rows(path):
        if r.get("TEST_ISSUE") == "Y" or r.get("ETF") == "Y" or r.get("NEXTSHARES") == "Y":
            continue
        symbol, name = _pick(r, "SYMBOL"), _pick(r, "SECURITY_NAME")
        if symbol and name:
            rows.append(ListingRow(symbol.upper(), Exchange.NASDAQ, _clean_us_name(name)))
    return rows


def parse_other_listed(path: Path) -> list[ListingRow]:
    """otherlisted.txt covers several venues; only NYSE (exchange code "N") is kept."""
    rows = []
    for r in _nasdaqtrader_rows(path):
        if r.get("EXCHANGE") != "N" or r.get("TEST_ISSUE") == "Y" or r.get("ETF") == "Y":
            continue
        symbol, name = _pick(r, "ACT_SYMBOL"), _pick(r, "SECURITY_NAME")
        if symbol and name:
            rows.append(ListingRow(symbol.upper(), Exchange.NYSE, _clean_us_name(name)))
    return rows


PARSERS = {
    "nse_equity_list": ("EQUITY_L.csv", parse_nse_equity_list),
    "bse_scrip_list": ("bse_scrips.*", parse_bse_scrips),
    "nasdaqtrader_nasdaqlisted": ("nasdaqlisted.txt", parse_nasdaq_listed),
    "nasdaqtrader_otherlisted": ("otherlisted.txt", parse_other_listed),
}


def discover_listing_files(directory: Path) -> list[ListingFile]:
    found: list[ListingFile] = []
    for source, (pattern, parser) in PARSERS.items():
        for path in sorted(directory.glob(pattern)):
            if path.name.endswith(".meta.json"):
                continue
            retrieved_at, url = read_metadata(path)
            found.append(
                ListingFile(
                    source=source,
                    path=path,
                    rows=parser(path),
                    retrieved_at=retrieved_at,
                    source_url=url or SOURCE_URLS[source],
                )
            )
    return found


# ------------------------------------------------------------------ upsert


def _dedupe(rows: Iterable[ListingRow]) -> list[ListingRow]:
    seen: dict[tuple[str, Exchange], ListingRow] = {}
    for row in rows:
        seen.setdefault((row.symbol, row.exchange), row)
    return list(seen.values())


async def upsert_listing(
    db: AsyncSession, listing: ListingFile, *, deactivate_missing: bool = True
) -> int:
    """Insert or update every row; mark securities previously loaded from the same source but
    absent from this file as inactive (delisted). Returns the number of rows written."""
    rows = _dedupe(listing.rows)
    batch: list[dict[str, Any]] = []
    written = 0
    for row in rows:
        batch.append(
            {
                "symbol": row.symbol,
                "exchange": row.exchange.value,
                "provider_symbol": to_provider_symbol(row.symbol, row.exchange),
                "name": row.name,
                "currency": CURRENCY_BY_EXCHANGE[row.exchange],
                "country": COUNTRY_BY_EXCHANGE[row.exchange],
                "industry": row.industry,
                "isin": row.isin,
                "is_active": True,
                "source": listing.source,
                "source_url": listing.source_url,
                "retrieved_at": listing.retrieved_at,
            }
        )
        if len(batch) >= 1000:
            written += await _flush(db, batch)
            batch = []
    if batch:
        written += await _flush(db, batch)

    if deactivate_missing and rows:
        await db.execute(
            update(Security)
            .where(
                Security.source == listing.source,
                Security.retrieved_at < listing.retrieved_at,
            )
            .values(is_active=False)
        )
    return written


async def _flush(db: AsyncSession, batch: Sequence[dict[str, Any]]) -> int:
    stmt = insert(Security).values(list(batch))
    excluded = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        constraint="uq_securities_symbol_exchange",
        set_={
            "name": excluded.name,
            "provider_symbol": excluded.provider_symbol,
            "currency": excluded.currency,
            "country": excluded.country,
            "isin": excluded.isin,
            # Keep an existing industry if this file has none.
            "industry": func.coalesce(excluded.industry, Security.__table__.c.industry),
            "is_active": True,
            "source": excluded.source,
            "source_url": excluded.source_url,
            "retrieved_at": excluded.retrieved_at,
        },
    )
    await db.execute(stmt)
    return len(batch)
