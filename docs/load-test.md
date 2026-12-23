# Load smoke test

Run on 2026-12-23 with `make load-smoke`: 20 simulated users for 60 seconds against one local API
process with stored data (no calls to data providers). Test file: `backend/tests/load/locustfile.py`.

| Request | Count | Failures | Median | 95% within | 99% within |
| --- | ---: | ---: | ---: | ---: | ---: |
| Search | 1,033 | 0 | 14 ms | 170 ms | 300 ms |
| Prices | 668 | 0 | 91 ms | 290 ms | 440 ms |
| Register | 20 | 0 | 170 ms | 338 ms | 338 ms |
| Login | 20 | 0 | 180 ms | 529 ms | 529 ms |
| **All** | **1,741** | **0** | **47 ms** | **250 ms** | **390 ms** |

An earlier run on the same laptop was slower (1,174 requests, no failures, search 95% within
890 ms, prices within 1,200 ms). The numbers depend on what else the computer is doing. They show
that nothing breaks at this load, not how a small free host will perform.
