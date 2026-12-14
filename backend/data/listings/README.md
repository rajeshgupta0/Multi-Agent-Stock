# Listing files

Put the official listing files here, then run `make load-securities` (or
`python -m scripts.load_securities` from `backend/`). These files are not committed
(`.gitignore`). See [docs/data-sources.md](../../../docs/data-sources.md) for download links.

| File | Exchange |
| --- | --- |
| `EQUITY_L.csv` | NSE |
| `bse_scrips.csv` (or `.json`) | BSE |
| `nasdaqlisted.txt` | Nasdaq |
| `otherlisted.txt` | NYSE (rows with exchange code `N`) |

Optional sidecar `<file>.meta.json`: `{"retrieved_at": "2026-12-02T12:00:00+00:00", "source_url": "..."}`.
Without one, the file's modification time is used as `retrieved_at`.
