from collections.abc import Iterator

import pytest
from httpx import AsyncClient

from app.agents.registry import register_agent, unregister_agent
from tests.helpers import assert_error, auth_header, register_and_login
from tests.unit.test_agents_foundation import ExampleAgent


@pytest.fixture
def example_registered() -> Iterator[None]:
    register_agent(ExampleAgent)
    yield
    unregister_agent("example")


async def test_agents_listed_with_schemas(client: AsyncClient, example_registered: None) -> None:
    headers = auth_header(await register_and_login(client))
    resp = await client.get("/api/v1/agents", headers=headers)
    assert resp.status_code == 200
    [agent] = [a for a in resp.json()["agents"] if a["name"] == "example"]
    assert agent["version"] == "0.0.1"
    assert agent["description"].startswith("Test-only")
    assert agent["input_schema"]["type"] == "object"
    assert "summary_text" in agent["output_schema"]["properties"]


async def test_agents_requires_auth(client: AsyncClient) -> None:
    assert_error(await client.get("/api/v1/agents"), 401, "UNAUTHORIZED")
