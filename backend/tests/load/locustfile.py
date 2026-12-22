"""Load smoke test for the search and price endpoints.

Run it against the e2e API (fixture market data, no network, relaxed rate limits):

    python -m tests.e2e_server &                      # API on :8100
    locust -f tests/load/locustfile.py --headless -u 20 -r 5 -t 60s \\
        --host http://127.0.0.1:8100 --csv load-results --exit-code-on-error 1

`make load-smoke` does both. Never point this at a deployment that calls real data providers:
it would burn their rate limits. Each simulated user registers its own throwaway account.

Pass criteria (checked in `on_quitting`, which sets the exit code): no failed requests and a
95th percentile under LOAD_P95_MS (default 1500 ms) for search and prices.
"""

from __future__ import annotations

import os
import random
import secrets

from locust import HttpUser, between, events, task
from locust.env import Environment

API = "/api/v1"
P95_LIMIT_MS = float(os.environ.get("LOAD_P95_MS", "1500"))
QUERIES = ["infy", "infosys", "INFY", "inf"]
SECURITIES = [("NSE", "INFY"), ("NASDAQ", "AAPL")]
PERIODS = ["1M", "6M", "1Y"]


class ResearchUser(HttpUser):
    wait_time = between(0.2, 1.0)

    def on_start(self) -> None:
        email = f"load-{secrets.token_hex(6)}@example.com"
        password = secrets.token_urlsafe(16)
        self.client.post(f"{API}/auth/register", json={"email": email, "password": password})
        r = self.client.post(f"{API}/auth/login", json={"email": email, "password": password})
        token = r.json()["access_token"]
        self.client.headers["Authorization"] = f"Bearer {token}"

    @task(3)
    def search(self) -> None:
        self.client.get(
            f"{API}/securities/search",
            params={"q": random.choice(QUERIES)},  # noqa: S311 - load pattern, not crypto
            name="search",
        )

    @task(2)
    def prices(self) -> None:
        exchange, symbol = random.choice(SECURITIES)  # noqa: S311
        self.client.get(
            f"{API}/securities/{exchange}/{symbol}/prices",
            params={"period": random.choice(PERIODS)},  # noqa: S311
            name="prices",
        )


@events.quitting.add_listener  # type: ignore[untyped-decorator]
def on_quitting(environment: Environment, **_: object) -> None:
    stats = environment.stats
    problems: list[str] = []
    if stats.total.num_failures:
        problems.append(f"{stats.total.num_failures} failed requests")
    for name in ("search", "prices"):
        entry = stats.get(name, "GET")
        if entry.num_requests == 0:
            problems.append(f"no {name} requests were made")
            continue
        p95 = entry.get_response_time_percentile(0.95)
        if p95 > P95_LIMIT_MS:
            problems.append(f"{name} p95 {p95:.0f} ms > {P95_LIMIT_MS:.0f} ms")
    if problems:
        print("LOAD SMOKE FAILED: " + "; ".join(problems))
        environment.process_exit_code = 1
    else:
        print("LOAD SMOKE PASSED")
