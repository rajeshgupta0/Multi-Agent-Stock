# StockSage

An AI-powered multi-agent system for market analysis and research. A registered user searches a
listed company (NSE, BSE, NYSE, Nasdaq), and specialised agents (Fundamental, Technical,
News & Sentiment, Risk) analyse validated market data. A LangGraph Supervisor coordinates them, and
their findings go into a sourced, timestamped research report saved to the user's history.

> For research and educational purposes only. Not investment advice.

Project rules and conventions live in [CLAUDE.md](CLAUDE.md).

**Live site:** not deployed yet. The setup is prepared in [docs/deployment.md](docs/deployment.md).

| Search | Research dashboard | Report |
| --- | --- | --- |
| ![Search](docs/screenshots/02-search.png) | ![Dashboard](docs/screenshots/05-dashboard-summary.png) | ![Report](docs/screenshots/11-report.png) |

More pictures: [user guide](docs/user-guide.md). Finished reports: [docs/sample-reports](docs/sample-reports/).

## Features

| Module | What it does |
| --- | --- |
| 1 Accounts | registration, login, preferences, watchlist |
| 2 Market data | company search, validated prices, profile and statements with provenance |
| 3 Fundamental agent | revenue, earnings, margins, debt, P/E, P/B, ROE; history and peer comparison |
| 4 Technical agent | SMA, EMA, RSI, MACD, volatility, trend |
| 5 News & Sentiment agent | sourced articles, events, sentiment, conflicting reports |
| 6 Risk agent | volatility against the benchmark, drawdown, financial and sector risks with evidence, data checks, three hypothetical scenarios, overall risk level |
| 7 LangGraph Supervisor | runs Fundamental, Technical and News in parallel, then Risk; bounded retries; conflicts between agents with both sides shown; live status. See [docs/supervisor-workflow.md](docs/supervisor-workflow.md) |
| 8 Reports | seven sections, A to G, every number traced to a stored value; PDF and Markdown |
| 9 Dashboard | one page per run with all results, charts, history, saved stocks, comparison |
| 10 Testing and deployment | API, agent, workflow and browser tests, evaluation with eight metrics, `/admin/metrics`, Docker and hosting files, CI |

```mermaid
flowchart LR
    U[Browser] --> A[FastAPI] --> S[LangGraph Supervisor]
    S --> F[Fundamental] & T[Technical] & N[News and Sentiment]
    F & T & N --> R[Risk] --> C[Consolidated result] --> P[Report]
    A --- D[(PostgreSQL)]
```


## Prerequisites

- Docker (for PostgreSQL 16)
- Python 3.11+
- Node.js 20+ (22 recommended)
- GNU make (on Windows: run from Git Bash or WSL)

## Quick start

```bash
make install     # creates .env (with a generated JWT_SECRET), backend venv, npm install
make dev         # Postgres (Docker) + migrations + API on :8000 + web app on :5173
make load-securities   # once: load listing files from backend/data/listings (see docs/data-sources.md)
```

Company search by name needs the official listing files (NSE, BSE, Nasdaq/NYSE) in
`backend/data/listings/`. See [docs/data-sources.md](docs/data-sources.md) for download links.

- Web app: <http://localhost:5173>
- API health: <http://localhost:8000/api/v1/health> returns `{"status":"ok","db":"ok","version":"0.1.0"}`
- API docs (OpenAPI): <http://localhost:8000/api/v1/docs>

Everything in containers instead: `docker compose --profile full up --build`.

## Settings

`make install` creates `.env` from [.env.example](.env.example), which describes every setting. The app works
without any key; each key adds something:

| Setting | Adds | Without it |
| --- | --- | --- |
| `LLM_API_KEY` | AI-written explanations, AI sentiment, source support check | Fixed text templates; FinBERT for sentiment |
| `SEC_USER_AGENT` | Official US filings (the SEC asks for a name and email) | Reported as a gap |
| `NEWSAPI_KEY`, `FINNHUB_API_KEY` | More news | GDELT and Yahoo Finance news |
| `NSE_ANNOUNCEMENTS_RSS_URL`, `BSE_ANNOUNCEMENTS_RSS_URL`, `NEWS_IR_RSS_FEEDS` | Official Indian announcements | Reported as a gap |
| `FMP_API_KEY` | A second source for statements | Yahoo Finance only |

Limits and terms of each source: [docs/data-sources.md](docs/data-sources.md). Never commit `.env`.

## Common commands

| Command        | What it does                                              |
| -------------- | --------------------------------------------------------- |
| `make dev`     | db (Docker) + backend (uvicorn --reload) + frontend (vite) |
| `make test`    | backend pytest + frontend vitest (needs `make db` running) |
| `make lint`    | ruff + mypy + eslint + tsc --noEmit                       |
| `make fmt`     | ruff format/fix + prettier                                |
| `make migrate` | alembic upgrade head                                      |
| `make e2e`     | Playwright tests (`npx playwright install chromium` once) |
| `make load-smoke` | load test with 20 simulated users                      |

Backend tests use a separate database (`<db name>_test`, or `TEST_DATABASE_URL`). It is dropped
and recreated on every run.

## Layout

```
backend/   FastAPI app (app/), Alembic migrations, pytest suite
frontend/  React 18 + Vite + TypeScript web app
docs/      architecture, calculations, data sources, API, agents
```

## Known limitations

- Not deployed yet. The production Docker images have not been run on the development PC, which has
  no Docker; the CI job `images` builds and starts them.
- No LLM key has been used so far. AI-written text is tested with a fake model only.
- Prices and statements come from Yahoo Finance through an unofficial client, for personal and
  educational use. Data can be missing or late, and the app then says "Not available".
- Without the optional settings above, no official announcements are searched.

## Documentation

| Topic | Document |
| --- | --- |
| Using the app | [user-guide.md](docs/user-guide.md), [demo-script.md](docs/demo-script.md) |
| The project | [project-report.md](docs/project-report.md), [requirements-audit.md](docs/requirements-audit.md), [final-checklist.md](docs/final-checklist.md) |
| Design | [architecture.md](docs/architecture.md), [agents.md](docs/agents.md), [supervisor-workflow.md](docs/supervisor-workflow.md), [api.md](docs/api.md) |
| Data and formulas | [data-sources.md](docs/data-sources.md), [calculations.md](docs/calculations.md) |
| Results | [verification-report.md](docs/verification-report.md), [evaluation-report.md](docs/evaluation-report.md), [load-test.md](docs/load-test.md), [lighthouse.md](docs/lighthouse.md) |
| Operation | [deployment.md](docs/deployment.md), [security.md](docs/security.md) |

For research and educational purposes only. Not investment advice.
