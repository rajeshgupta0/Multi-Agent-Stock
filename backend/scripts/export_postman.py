"""Write the Postman collection from the API's own OpenAPI schema.

Usage: python -m scripts.export_postman   -> docs/postman/StockSage.postman_collection.json

The collection holds no real credentials: `email` and `password` are placeholders to fill in, and
the login request stores the returned token in the `access_token` variable.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.api.openapi_docs import SAMPLE_ID
from app.main import create_app

OUT = Path(__file__).resolve().parents[2] / "docs/postman/StockSage.postman_collection.json"
VARIABLES = {
    "base_url": "http://localhost:8000",
    "email": "user@example.com",
    "password": "",
    "access_token": "",
    "exchange": "NSE",
    "symbol": "INFY",
    "task_id": SAMPLE_ID,
    "report_id": SAMPLE_ID,
    "item_id": SAMPLE_ID,
}
# Saves values from a response so that the next requests work without copying anything.
SAVE: dict[str, list[str]] = {
    "POST /api/v1/auth/login": [
        "pm.test('signed in', () => pm.response.to.have.status(200));",
        "pm.collectionVariables.set('access_token', pm.response.json().access_token);",
    ],
    "POST /api/v1/research": [
        "pm.test('accepted', () => pm.response.to.have.status(202));",
        "pm.collectionVariables.set('task_id', pm.response.json().task_id);",
    ],
}


def _request(method: str, path: str, op: dict[str, Any]) -> dict[str, Any]:
    raw = "{{base_url}}" + re.sub(r"\{(\w+)\}", r"{{\1}}", path)
    query = [
        {
            "key": p["name"],
            "value": str(p.get("example", p["schema"].get("default", ""))),
            "disabled": not (p.get("required") or "example" in p),
        }
        for p in op.get("parameters", [])
        if p["in"] == "query"
    ]
    active = [f"{q['key']}={q['value']}" for q in query if not q["disabled"]]
    url: dict[str, Any] = {
        "raw": raw + ("?" + "&".join(active) if active else ""),
        "host": ["{{base_url}}"],
        "path": raw.removeprefix("{{base_url}}/").split("/"),
    }
    if query:
        url["query"] = query
    request: dict[str, Any] = {
        "method": method.upper(),
        "header": [],
        "url": url,
        "description": op.get("description", ""),
    }
    body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("example")
    if body is not None:
        body = {k: f"{{{{{k}}}}}" if k in ("email", "password") else v for k, v in body.items()}
        request["header"].append({"key": "Content-Type", "value": "application/json"})
        request["body"] = {"mode": "raw", "raw": json.dumps(body, indent=2)}
    return request


def build() -> dict[str, Any]:
    schema = create_app().openapi()
    folders: dict[str, list[dict[str, Any]]] = {}
    for path, operations in schema["paths"].items():
        for method, op in operations.items():
            name = f"{method.upper()} {path}"
            item: dict[str, Any] = {"name": op["summary"], "request": _request(method, path, op)}
            if name in SAVE:
                script = {"type": "text/javascript", "exec": SAVE[name]}
                item["event"] = [{"listen": "test", "script": script}]
            folders.setdefault(op["tags"][0], []).append(item)
    return {
        "info": {
            "name": "StockSage API",
            "description": schema["info"]["description"],
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "auth": {
            "type": "bearer",
            "bearer": [{"key": "token", "value": "{{access_token}}", "type": "string"}],
        },
        "variable": [{"key": k, "value": v} for k, v in VARIABLES.items()],
        "item": [{"name": tag, "item": items} for tag, items in folders.items()],
    }


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
