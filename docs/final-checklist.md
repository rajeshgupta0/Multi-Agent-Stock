# Final project completion checklist

State on 2026-12-23. ✅ done and tested · ⚠️ partly done · ❌ not done. Code and tests for every line:
[requirements-audit.md](requirements-audit.md).

## Module 8: report generation

| | Item | Evidence |
| --- | --- | --- |
| ✅ | Report starts only after the analyses | [workflow.py](../backend/app/supervisor/workflow.py), [supervisor-workflow.md](supervisor-workflow.md) |
| ✅ | Sections A to G | [INFY report](sample-reports/INFY_NSE_2026-12-22_report.md), [AAPL report](sample-reports/AAPL_NASDAQ_2026-12-22_report.md) |
| ✅ | Only real data; every number is a stored value | [test_report_traceability.py](../backend/tests/unit/test_report_traceability.py) |
| ✅ | Sources with link, publication date and retrieval time | Section G of the sample reports |
| ✅ | Limitations and conflicts are shown | Sections F and G of the sample reports |
| ✅ | PDF and Markdown download | [INFY PDF](sample-reports/INFY_NSE_2026-12-22_report.pdf), [AAPL PDF](sample-reports/AAPL_NASDAQ_2026-12-22_report.pdf) |
| ✅ | Report saved in the database | [test_reports.py](../backend/tests/integration/test_reports.py) |

## Module 9: dashboard

| | Item | Evidence |
| --- | --- | --- |
| ✅ | Search by name or ticker | [Picture](screenshots/02-search.png) |
| ✅ | Task status: Pending, In Progress, Completed, Failed (and Partial) | [Picture](screenshots/04-progress.png) |
| ✅ | Price and indicator charts | [Picture](screenshots/07-dashboard-technical.png) |
| ✅ | Fundamental, news and risk sections | [Fundamentals](screenshots/06-dashboard-fundamentals.png), [news](screenshots/08-dashboard-news.png), [risk](screenshots/09-dashboard-risk.png) |
| ✅ | Consolidated report in the app, with downloads | [Picture](screenshots/11-report.png) |
| ✅ | Saved stocks | [Picture](screenshots/13-watchlist.png) |
| ✅ | Research history and previous reports | [Picture](screenshots/12-history.png) |
| ✅ | Users see only their own data | [isolation.spec.ts](../frontend/e2e/isolation.spec.ts), [test_api_matrix.py](../backend/tests/integration/test_api_matrix.py) |
| ✅ | Six connected tables | [Diagram](architecture.md#database-the-six-main-tables) |

## Module 10: testing and deployment

| | Item | Evidence |
| --- | --- | --- |
| ✅ | API tests, Postman collection | [test_api_matrix.py](../backend/tests/integration/test_api_matrix.py), [collection](postman/StockSage.postman_collection.json) |
| ✅ | Calculation validation | [verification-report.md](verification-report.md) |
| ✅ | Agent tests | [unit tests](../backend/tests/unit/), [contract tests](../backend/tests/contract/test_agent_contracts.py) |
| ✅ | Supervisor tests | [test_supervisor_workflow.py](../backend/tests/integration/test_supervisor_workflow.py) |
| ✅ | Error-handling tests | [test_error_handling.py](../backend/tests/integration/test_error_handling.py), [service.test.tsx](../frontend/src/features/polish/service.test.tsx) |
| ⚠️ | Citation checks | Links are checked. The check "does the source support the statement" needs an LLM key |
| ✅ | Full workflow, INFY and AAPL, real data | [workflow.spec.ts](../frontend/e2e/workflow.spec.ts) |
| ⚠️ | Eight evaluation metrics | [evaluation-report.md](evaluation-report.md): the support check is not measured, and the cost is zero because no LLM ran |
| ✅ | API keys protected | [scan_secrets.py](../scripts/scan_secrets.py), [security.md](security.md) |
| ✅ | CORS, logging, access controls | [security.md](security.md) |
| ❌ | Frontend and backend deployed | Prepared; the project owner must create the accounts: [deployment.md](deployment.md#steps) |
| ❌ | HTTPS | Configured, but can be shown only on the live site |
