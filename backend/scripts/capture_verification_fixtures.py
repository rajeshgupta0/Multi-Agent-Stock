"""ONE-TIME capture of real market data for the calculation verification (network).

Fetches, through the app's own yfinance provider, for INFY (NSE) and AAPL (Nasdaq):
raw (unadjusted) daily OHLCV for a fixed two-year window, annual + quarterly income
statements, the annual balance sheet and the profile (shares outstanding). Everything is
saved unchanged under tests/fixtures/verification/<EXCHANGE>_<SYMBOL>/ with a meta.json
recording source, source_url, provider symbol and retrieved_at (UTC).

The saved files are REAL data and are only used by tests and scripts/verify_calculations.py.
Re-running overwrites them (and changes the verification inputs), so do it deliberately:

    python -m scripts.capture_verification_fixtures
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from app.core.cache import get_cache
from app.core.markets import Exchange
from app.providers.base import SecurityRef
from app.providers.yfinance_provider import YFinanceProvider

ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "verification"
WINDOW = (date(2024, 12, 2), date(2026, 12, 1))  # end exclusive
SECURITIES = [SecurityRef("INFY", Exchange.NSE), SecurityRef("AAPL", Exchange.NASDAQ)]


def _frame_json(frame: Any) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(frame.to_json(orient="split", date_format="iso"))
    return doc


async def capture(provider: YFinanceProvider, sec: SecurityRef) -> None:
    out = ROOT / f"{sec.exchange.value}_{sec.symbol}"
    out.mkdir(parents=True, exist_ok=True)
    retrieved: dict[str, str] = {}

    prices = await provider.get_price_history(sec, *WINDOW, "1d", adjusted=False)
    frame = prices.data.frame.copy()
    frame.index = [d.date().isoformat() for d in frame.index]
    frame.index.name = "trade_date"
    frame.to_csv(out / "prices.csv", float_format="%.6f")
    retrieved["prices"] = prices.provenance.retrieved_at.isoformat()

    for name, call in (
        ("income_annual", provider.get_income_statement(sec, "annual")),
        ("income_quarterly", provider.get_income_statement(sec, "quarterly")),
        ("balance_annual", provider.get_balance_sheet(sec, "annual")),
    ):
        result = await call
        doc = {"currency": result.data.currency, "frame": _frame_json(result.data.frame)}
        (out / f"{name}.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        retrieved[name] = result.provenance.retrieved_at.isoformat()

    profile = await provider.get_profile(sec)
    prof = asdict(profile.data)
    prof.pop("description", None)  # long provider prose: not needed, not stored
    (out / "profile.json").write_text(json.dumps(prof, indent=1, default=str), encoding="utf-8")
    retrieved["profile"] = profile.provenance.retrieved_at.isoformat()

    meta = {
        "label": "REAL market data captured once for calculation verification. Test use only.",
        "source": "yfinance",
        "source_url": f"https://finance.yahoo.com/quote/{prices.provenance.provider_symbol}",
        "provider_symbol": prices.provenance.provider_symbol,
        "symbol": sec.symbol,
        "exchange": sec.exchange.value,
        "currency": sec.currency,
        "price_basis": "raw (auto_adjust=False; adj_close column kept)",
        "price_window": {"start": WINDOW[0].isoformat(), "end_exclusive": WINDOW[1].isoformat()},
        "retrieved_at": retrieved,
        "captured_by": "scripts/capture_verification_fixtures.py",
        "captured_at": datetime.now(UTC).isoformat(),
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"{sec.exchange.value}:{sec.symbol}: {len(frame)} bars -> {out}")


async def main() -> None:
    provider = YFinanceProvider(get_cache(), 0)
    for sec in SECURITIES:
        await capture(provider, sec)


if __name__ == "__main__":
    asyncio.run(main())
