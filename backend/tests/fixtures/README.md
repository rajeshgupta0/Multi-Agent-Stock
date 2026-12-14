# Test fixtures

Only **real data**, clearly labelled with its source and retrieval date, may live here
(CLAUDE.md rule 2). Fixtures are used by tests only and are never imported by app code.

Each fixture file states, in the file or a sidecar `<file>.meta.json`:

- `source_url`: where it was retrieved
- `retrieved_at`: UTC timestamp
- `label`: anything unusual about how it was produced

## listings/

Small excerpts of official listing files, used by the search and loader tests.

| File | Origin |
| --- | --- |
| `EQUITY_L.csv` | Rows copied verbatim from NSE's EQUITY_L.csv, downloaded 2026-12-02 |
| `nasdaqlisted.txt` | Rows copied verbatim from nasdaqtrader.com, downloaded 2026-12-02 |
| `otherlisted.txt` | Rows copied verbatim from nasdaqtrader.com, downloaded 2026-12-02 |
| `bse_scrips.csv` | **Hand-transcribed** (see its `.meta.json`): BSE blocked automated download |

## verification/

Real market data captured **once** by `scripts/capture_verification_fixtures.py` through the
app's yfinance provider, for the independent calculation check
(`scripts/verify_calculations.py`, `tests/verification/`, `docs/verification-report.md`).

| Folder | Contents | Provenance |
| --- | --- | --- |
| `NSE_INFY/` | 494 raw daily bars (2024-12-02 to 2026-11-30, INR), annual + quarterly income statements, annual balance sheet, profile numbers | `meta.json`: source yfinance, source_url, retrieved_at per file |
| `NASDAQ_AAPL/` | 500 raw daily bars (2024-12-02 to 2026-11-30, USD), same statements and profile numbers | `meta.json` |

Files are stored exactly as the provider returned them, except that the long company
description is dropped from `profile.json`. Do not edit them by hand: re-run the capture
script deliberately (it changes the verification inputs).
