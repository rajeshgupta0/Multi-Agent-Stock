"""/docs covers every endpoint, and the Postman collection matches the API and holds no secrets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.api.openapi_docs import DOCS
from scripts import export_postman


async def test_every_endpoint_has_a_description_and_examples(app: FastAPI) -> None:
    seen = set()
    for path, operations in app.openapi()["paths"].items():
        for method, op in operations.items():
            seen.add((method, path))
            assert len(op.get("description", "")) > 15, f"{method} {path} has no description"
            body = op.get("requestBody")
            if body:
                assert body["content"]["application/json"].get("example"), f"{method} {path}"
            for p in op.get("parameters", []):
                if p["in"] == "path":
                    assert "example" in p, f"{method} {path}: {p['name']}"
    assert seen == set(DOCS)  # no entry left over from a removed endpoint


async def test_docs_page_opens(client: AsyncClient) -> None:
    r = await client.get("/docs", follow_redirects=True)
    assert r.status_code == 200 and "swagger" in r.text.lower()


def test_postman_collection_is_current_and_has_no_secrets() -> None:
    stored = json.loads(Path(export_postman.OUT).read_text(encoding="utf-8"))
    assert stored == json.loads(json.dumps(export_postman.build())), (
        "run: python -m scripts.export_postman"
    )
    values = {v["key"]: v["value"] for v in stored["variable"]}
    assert values["access_token"] == "" and values["password"] == ""


@pytest.mark.parametrize("name", ["POST /api/v1/auth/login", "POST /api/v1/research"])
def test_postman_requests_store_what_the_next_ones_need(name: str) -> None:
    assert name in export_postman.SAVE
