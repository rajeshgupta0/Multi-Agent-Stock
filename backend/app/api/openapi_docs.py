"""Descriptions and examples for the interactive API documentation (/docs).

Kept in one table so every endpoint is covered: `tests/integration/test_api_docs.py` fails when an
endpoint is added without an entry. `python -m scripts.export_postman` builds the Postman
collection from the same data.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

INTRO = (
    "Research on listed companies (NSE, BSE, NYSE, Nasdaq) by four coordinated agents.\n\n"
    "Sign in with `POST /api/v1/auth/login`, then send `Authorization: Bearer <access_token>`. "
    'Every error has the shape `{"error": {"code", "message", "details"}}`. '
    "Another user's data always answers 404.\n\n"
    "For research and educational purposes only. Not investment advice."
)
COMPANY = {"exchange": "NSE", "symbol": "INFY", "period": "1Y"}
START = {
    "company_name": "Infosys Limited",
    "ticker": "INFY",
    "market": "NSE",
    "analysis_period": "1Y",
}
SAMPLE_ID = "3f2b8c1e-5d4a-4c57-9b0e-2a7d1f6c8e90"

# (method, path) -> (description, example request body)
V1 = "/api/v1"
DOCS: dict[tuple[str, str], tuple[str, dict[str, Any] | None]] = {
    ("get", f"{V1}/health"): (
        "Whether the API is up and can reach its database. Needs no sign-in.",
        None,
    ),
    ("get", f"{V1}/health/details"): (
        "Admins only: state of each data provider, the task queue and the connection pool.",
        None,
    ),
    ("get", f"{V1}/admin/metrics"): (
        "Admins only: the evaluation metrics that can be read from the database.",
        None,
    ),
    ("post", f"{V1}/auth/register"): (
        "Create an account. The password needs at least 10 characters with a letter and a digit.",
        {
            "email": "user@example.com",
            "password": "choose-a-password-1",
            "full_name": "Example User",
        },
    ),
    ("post", f"{V1}/auth/login"): (
        "Sign in. Returns a 15-minute access token and sets the refresh token as an httpOnly cookie.",
        {"email": "user@example.com", "password": "choose-a-password-1"},
    ),
    ("post", f"{V1}/auth/refresh"): (
        "Exchange the refresh cookie for a new access token. The cookie is replaced each time.",
        None,
    ),
    ("post", f"{V1}/auth/logout"): ("Revoke the refresh token and clear its cookie.", None),
    ("get", f"{V1}/auth/me"): ("The signed-in user.", None),
    ("patch", f"{V1}/auth/me"): ("Change the display name.", {"full_name": "New Name"}),
    ("delete", f"{V1}/auth/me"): (
        "Delete the signed-in account with all its research, reports and saved stocks. "
        "Needs the password. Cannot be undone.",
        {"password": "choose-a-password-1"},
    ),
    ("post", f"{V1}/auth/me/change-password"): (
        "Change the password and sign out every other session.",
        {"current_password": "choose-a-password-1", "new_password": "another-password-2"},
    ),
    ("get", f"{V1}/securities/search"): (
        "Find companies by name or ticker, best match first.",
        None,
    ),
    ("get", f"{V1}/securities/{{exchange}}/{{symbol}}"): (
        "One listed company with its currency.",
        None,
    ),
    ("get", f"{V1}/securities/{{exchange}}/{{symbol}}/prices"): (
        "Validated open, high, low, close and volume bars. `retrieved_at` is separate from each trade "
        "date, and `served_from` says whether the data came from the store or the provider.",
        None,
    ),
    ("get", f"{V1}/securities/{{exchange}}/{{symbol}}/profile"): (
        "Company profile. Fields the provider did not return are listed in `unavailable_fields`.",
        None,
    ),
    ("get", f"{V1}/securities/{{exchange}}/{{symbol}}/financials"): (
        "Income statement, balance sheet or cash flow, annual or quarterly, as reported.",
        None,
    ),
    ("get", f"{V1}/securities/{{exchange}}/{{symbol}}/news"): (
        "Relevant articles and official announcements with source links and publication dates.",
        None,
    ),
    ("post", f"{V1}/research"): (
        "Start a research run in the background. If the same run is already in progress, that task "
        "is returned instead of a new one.",
        START,
    ),
    ("get", f"{V1}/research"): (
        "The signed-in user's research history, newest first, with filters and paging.",
        None,
    ),
    ("get", f"{V1}/research/{{task_id}}/status"): (
        "Live status of the run: the current step and one row per agent.",
        None,
    ),
    ("get", f"{V1}/research/{{task_id}}"): (
        "The task with every validated agent output, the consolidated result and the audit rows.",
        None,
    ),
    ("delete", f"{V1}/research/{{task_id}}"): (
        "Delete the task with its results and reports.",
        None,
    ),
    ("post", f"{V1}/research/{{task_id}}/rerun"): (
        "Run the same research again as a new task. The old one is kept.",
        None,
    ),
    ("post", f"{V1}/research/{{task_id}}/events-token"): (
        "A short-lived token for the event stream, because browsers cannot send an "
        "Authorization header with EventSource.",
        None,
    ),
    ("get", f"{V1}/research/{{task_id}}/events"): (
        "Server-Sent Events: a `status` event on every change, then `done`.",
        None,
    ),
    ("get", f"{V1}/research/{{task_id}}/report"): (
        "Download the stored report as `pdf`, `md` or `json`.",
        None,
    ),
    ("post", f"{V1}/research/{{task_id}}/report/regenerate"): (
        "Build a new version of the report from the stored results. The analyses do not run again.",
        None,
    ),
    ("get", f"{V1}/research/{{task_id}}/summary"): (
        "Executive summary, themed findings and conflicts of a finished task.",
        None,
    ),
    ("get", f"{V1}/reports"): ("The signed-in user's reports, newest first.", None),
    ("get", f"{V1}/reports/{{report_id}}"): ("One report as structured sections.", None),
    ("get", f"{V1}/workspace/summary"): (
        "Dashboard data: saved stocks with stored prices, recent research and recent reports.",
        None,
    ),
    ("get", f"{V1}/compare"): (
        "Compare 2 to 4 companies that trade in the same currency.",
        None,
    ),
    ("get", f"{V1}/watchlist"): ("The signed-in user's saved stocks.", None),
    ("post", f"{V1}/watchlist"): (
        "Add a company to the saved stocks, with an optional note.",
        {"exchange": "NSE", "symbol": "TCS", "note": "IT services"},
    ),
    ("patch", f"{V1}/watchlist/{{item_id}}"): (
        "Change the note on a saved stock.",
        {"note": "Results in January"},
    ),
    ("delete", f"{V1}/watchlist/{{item_id}}"): ("Remove a saved stock.", None),
    ("get", f"{V1}/preferences"): ("Preferred markets and analysis period.", None),
    ("put", f"{V1}/preferences"): (
        "Save preferred markets and analysis period.",
        {"preferred_exchanges": ["NSE", "BSE"], "analysis_period": "1Y"},
    ),
    ("get", f"{V1}/agents"): ("The available agents and their versions.", None),
    ("post", f"{V1}/agents/fundamental/run"): (
        "Run only the Fundamental agent: revenue, earnings, margins, debt, P/E, P/B, ROE and peers.",
        COMPANY,
    ),
    ("post", f"{V1}/agents/technical/run"): (
        "Run only the Technical agent: moving averages, RSI, MACD, volatility and trend.",
        COMPANY,
    ),
    ("post", f"{V1}/agents/news/run"): (
        "Run only the News and Sentiment agent: articles, sentiment, events, conflicting reports.",
        {"exchange": "NSE", "symbol": "INFY"},
    ),
    ("post", f"{V1}/agents/risk/run"): (
        "Run only the Risk agent. Without the other agents' results it reports those gaps.",
        COMPANY,
    ),
    ("post", "/api/research"): (
        "Same as `POST /api/v1/research` (path used in the Module 7 document).",
        START,
    ),
    ("get", "/api/research/{task_id}/status"): (
        "Same as `GET /api/v1/research/{task_id}/status` (path used in the Module 7 document).",
        None,
    ),
}
PARAMETER_EXAMPLES: dict[str, Any] = {
    "exchange": "NSE",
    "symbol": "INFY",
    "task_id": SAMPLE_ID,
    "report_id": SAMPLE_ID,
    "item_id": SAMPLE_ID,
    "q": "Infosys",
    "period": "1Y",
    "interval": "1d",
    "statement": "income",
    "format": "pdf",
    "securities": "NSE:INFY,NSE:TCS",
}
ERROR_SCHEMA = {
    "type": "object",
    "properties": {
        "error": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "message": {"type": "string"},
                "details": {},
            },
        }
    },
}
PUBLIC = {f"{V1}/health", f"{V1}/auth/register", f"{V1}/auth/login", f"{V1}/auth/refresh"}


def _error(description: str, code: str, message: str) -> dict[str, Any]:
    example = {"error": {"code": code, "message": message, "details": None}}
    return {
        "description": description,
        "content": {"application/json": {"schema": ERROR_SCHEMA, "example": example}},
    }


def _document(method: str, path: str, operation: dict[str, Any]) -> None:
    entry = DOCS.get((method, path))
    if entry is None:
        return
    description, example = entry
    operation["description"] = description
    if example is not None and "requestBody" in operation:
        operation["requestBody"]["content"]["application/json"]["example"] = example
    for p in operation.get("parameters", []):
        if p["name"] in PARAMETER_EXAMPLES:
            p["example"] = PARAMETER_EXAMPLES[p["name"]]
    responses = operation["responses"]
    if "422" in responses:
        responses["422"] = _error("Invalid input", "VALIDATION_ERROR", "Request validation failed")
    if path not in PUBLIC:
        responses["401"] = _error("Not signed in", "UNAUTHORIZED", "Not authenticated")
    if "{" in path:
        responses["404"] = _error("Not found, or not yours", "NOT_FOUND", "Not found")


def install(app: FastAPI) -> None:
    """Replace app.openapi with a documented version of the generated schema."""

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(
                title=app.title, version=app.version, description=INTRO, routes=app.routes
            )
            for path, operations in schema["paths"].items():
                for method, operation in operations.items():
                    _document(method, path, operation)
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
