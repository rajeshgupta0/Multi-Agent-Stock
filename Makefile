# StockSage developer commands. Requires GNU make, Docker, Python 3.11+ and Node 20+.
# On Windows run these from Git Bash (or WSL).

SHELL := bash
.DEFAULT_GOAL := help

ifeq ($(OS),Windows_NT)
  VENV_BIN := .venv/Scripts
else
  VENV_BIN := .venv/bin
endif
PY := $(VENV_BIN)/python

.PHONY: help install env db dev backend frontend test test-backend test-frontend \
        lint lint-backend lint-frontend fmt migrate revision e2e down load-securities \
        audit secrets migrations-check explain security coverage load-smoke

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

env: ## Create .env from .env.example (with a generated JWT_SECRET) if it does not exist
	@test -f .env || ( \
	  secret=$$(python -c "import secrets; print(secrets.token_urlsafe(48))") && \
	  sed "s|^JWT_SECRET=$$|JWT_SECRET=$$secret|" .env.example > .env && \
	  echo "Created .env with a generated JWT_SECRET." )

install: env ## Create the backend venv and install backend + frontend dependencies
	cd backend && python -m venv .venv && $(PY) -m pip install --upgrade pip && $(PY) -m pip install -e ".[dev,load]"
	cd frontend && npm install

db: ## Start Postgres (Docker) and wait until it is healthy
	docker compose up -d --wait db

migrate: ## Apply database migrations (alembic upgrade head)
	cd backend && $(PY) -m alembic upgrade head

load-securities: ## Load listing files from backend/data/listings into the securities table
	cd backend && $(PY) -m scripts.load_securities

revision: ## Create a migration: make revision m="add something"
	cd backend && $(PY) -m alembic revision --autogenerate -m "$(m)"

dev: env db migrate ## Run db (Docker) + backend (uvicorn --reload) + frontend (vite)
	@trap 'kill 0' INT TERM EXIT; \
	(cd backend && $(PY) -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000) & \
	(cd frontend && npm run dev) & \
	wait

backend: ## Run only the backend dev server
	cd backend && $(PY) -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

frontend: ## Run only the frontend dev server
	cd frontend && npm run dev

test: test-backend test-frontend ## Backend pytest + frontend vitest

test-backend: ## Backend tests (needs Postgres running: make db)
	cd backend && $(PY) -m pytest

test-frontend: ## Frontend unit tests
	cd frontend && npm test

lint: lint-backend lint-frontend ## ruff + mypy + eslint + tsc --noEmit

lint-backend:
	cd backend && $(PY) -m ruff check . && $(PY) -m ruff format --check . && $(PY) -m mypy

lint-frontend:
	cd frontend && npm run lint && npm run typecheck

fmt: ## Auto-format backend (ruff) and frontend (prettier)
	cd backend && $(PY) -m ruff check --fix . && $(PY) -m ruff format .
	cd frontend && npm run fmt

coverage: ## Backend tests with coverage of agents, supervisor, reports, services, validation (>= 85%)
	cd backend && $(PY) -m pytest --cov --cov-report=term --cov-report=html

load-smoke: ## 60-second load test of search and prices (starts nothing: run `python -m tests.e2e_server` first)
	cd backend && $(PY) -m locust -f tests/load/locustfile.py --headless -u 20 -r 5 -t 60s --host http://127.0.0.1:8100 --only-summary --exit-code-on-error 1

e2e: ## Playwright end-to-end tests (first time: cd frontend && npx playwright install chromium)
	cd frontend && npm run e2e

audit: ## Dependency audit: pip-audit (backend) + npm audit --audit-level=high (frontend)
	cd backend && $(PY) -m pip_audit --progress-spinner off
	cd frontend && npm audit --audit-level=high

secrets: ## Scan the repository for leaked keys and tokens
	backend/$(PY) scripts/scan_secrets.py

migrations-check: ## Every migration reversible: upgrade -> downgrade base -> upgrade -> check (scratch DB)
	cd backend && $(PY) -m scripts.check_migrations

explain: ## EXPLAIN ANALYZE hot queries on synthetic volume (rolled back, nothing stored)
	cd backend && $(PY) -m scripts.explain_hot_queries

security: secrets audit migrations-check ## All security checks

down: ## Stop containers (data volume is kept)
	docker compose down
