# StockSage

An AI-powered multi-agent system for market analysis and research. A registered user searches a
listed company (NSE, BSE, NYSE, Nasdaq), and specialised agents (Fundamental, Technical,
News & Sentiment, Risk) analyse validated market data. A LangGraph Supervisor coordinates them, and
their findings go into a sourced, timestamped research report saved to the user's history.

> For research and educational purposes only. Not investment advice.

Project rules and conventions live in [CLAUDE.md](CLAUDE.md).

## Features

| Module | What it does |
| --- | --- |
| 1 Accounts | registration, login, preferences, watchlist |
| 2 Market data | company search, validated prices, profile and statements with provenance |
| 3 Fundamental agent | ratios, history, peer comparison |
| 4 Technical agent | SMA, EMA, RSI, MACD, volatility, trend |
| 5 News & Sentiment agent | sourced articles, events, sentiment, conflicting reports |
| 6 Risk agent | volatility against the benchmark, drawdown, financial and sector risks with evidence, data checks, three hypothetical scenarios, overall risk level |
| 7 LangGraph Supervisor | runs Fundamental, Technical and News in parallel, then Risk; bounded retries; conflicts between agents with both sides shown; live status. See [docs/supervisor-workflow.md](docs/supervisor-workflow.md) |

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

## Common commands

| Command        | What it does                                              |
| -------------- | --------------------------------------------------------- |
| `make dev`     | db (Docker) + backend (uvicorn --reload) + frontend (vite) |
| `make test`    | backend pytest + frontend vitest (needs `make db` running) |
| `make lint`    | ruff + mypy + eslint + tsc --noEmit                       |
| `make fmt`     | ruff format/fix + prettier                                |
| `make migrate` | alembic upgrade head                                      |
| `make e2e`     | Playwright tests (`npx playwright install chromium` once) |

Backend tests use a separate database (`<db name>_test`, or `TEST_DATABASE_URL`). It is dropped
and recreated on every run.

## Layout

```
backend/   FastAPI app (app/), Alembic migrations, pytest suite
frontend/  React 18 + Vite + TypeScript web app
docs/      architecture, calculations, data sources, API, agents
```

## Documentation

- [docs/architecture.md](docs/architecture.md)
- [docs/api.md](docs/api.md)
- [docs/calculations.md](docs/calculations.md)
- [docs/data-sources.md](docs/data-sources.md)
- [docs/agents.md](docs/agents.md)
- [docs/supervisor-workflow.md](docs/supervisor-workflow.md)
