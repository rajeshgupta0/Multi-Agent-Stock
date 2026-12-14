# OHLCV validation fixtures — SYNTHETIC TEST DATA

**These are hand-written test fixtures, not market data.** Each file is built to trigger
one validation rule (duplicates, missing close, high < low, and so on). Prices are made-up
numbers with no relation to any real security. They exist only so that
`tests/unit/test_ohlcv_validation.py` can check the pipeline. They are never loaded by
application code.

(CLAUDE.md rule 2 normally allows only real historical data in fixtures. These synthetic files
were requested explicitly for edge-case validation tests, which real data cannot reliably
produce, such as high < low.)

| File | Exercises |
| --- | --- |
| `clean.csv` | 10 consistent weekday bars → quality 100 |
| `duplicates.csv` | one identical duplicate, one conflicting duplicate (with `retrieved_at`) |
| `missing_values.csv` | missing close, missing high, missing volume |
| `inconsistent.csv` | high < low, close above high beyond tolerance, close within tolerance, negative volume, zero price |
| `unsorted.csv` | rows out of order |
| `gap.csv` | a 10-business-day hole (reported) and a 1-day hole (not reported) |
| `extreme_move.csv` | a +60% day |
| `bad_dates.csv` | an unparseable date |
