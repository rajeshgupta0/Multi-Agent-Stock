"""Smoke test of a running StockSage site, with throwaway accounts that are deleted at the end.

    python -m scripts.smoke_test_deployed https://your-app.vercel.app [--ticker INFY --market NSE]

Checks health, HTTPS and security headers, sign-up and login, search, one full research run,
the report downloads, and that a second account cannot see the first one's data.
"""

from __future__ import annotations

import argparse
import secrets
import sys
import time
from collections.abc import Callable
from typing import Any

import httpx

RUN_TIMEOUT_SECONDS = 360


class Smoke:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        # A free instance that sleeps can need a minute for its first answer.
        self.http = httpx.Client(base_url=f"{self.base}/api/v1", timeout=90)
        self.failed = 0

    def step(self, name: str, action: Callable[[], str]) -> bool:
        started = time.monotonic()
        try:
            detail, ok = action(), True
        except Exception as exc:  # report and go on, so that the accounts are deleted
            detail, ok = f"{type(exc).__name__}: {exc}", False
            self.failed += 1
        seconds = time.monotonic() - started
        print(f"{'PASS' if ok else 'FAIL'}  {name:<36} {seconds:6.1f} s  {detail}", flush=True)
        return ok

    def call(self, method: str, path: str, expected: int = 200, **kwargs: Any) -> httpx.Response:
        response = self.http.request(method, path, **kwargs)
        if response.status_code != expected:
            raise RuntimeError(f"HTTP {response.status_code}, expected {expected}")
        return response


class Account:
    def __init__(self, smoke: Smoke) -> None:
        self.smoke = smoke
        self.body = {
            "email": f"smoke-{secrets.token_hex(6)}@example.com",
            "password": f"a1{secrets.token_urlsafe(18)}",
        }
        self.headers: dict[str, str] = {}

    def open(self) -> str:
        self.smoke.call("POST", "/auth/register", 201, json=self.body)
        token = self.smoke.call("POST", "/auth/login", json=self.body).json()["access_token"]
        self.headers = {"Authorization": f"Bearer {token}"}
        return "registered and signed in"

    def delete(self) -> str:
        body = {"password": self.body["password"]}
        self.smoke.call("DELETE", "/auth/me", 204, headers=self.headers, json=body)
        self.smoke.call("POST", "/auth/login", 401, json=self.body)
        return "deleted with all its data"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    parser.add_argument("--ticker", default="INFY")
    parser.add_argument("--market", default="NSE")
    args = parser.parse_args()
    s = Smoke(args.base_url)
    local = httpx.URL(s.base).host in ("localhost", "127.0.0.1")
    alice, bob = Account(s), Account(s)
    task = {"id": ""}

    def health() -> str:
        r = s.call("GET", "/health")
        if r.json()["db"] != "ok":
            raise RuntimeError("the database is down")
        return f"version {r.json()['version']}, database ok"

    def transport() -> str:
        r = s.call("GET", "/health")
        if r.headers.get("x-content-type-options") != "nosniff":
            raise RuntimeError("security headers are missing")
        if local:
            return "security headers present (HTTPS not checked on localhost)"
        if r.url.scheme != "https" or "strict-transport-security" not in r.headers:
            raise RuntimeError("HTTPS or HSTS is missing")
        plain = httpx.get(s.base.replace("https://", "http://", 1), timeout=30)
        if not plain.headers.get("location", "").startswith("https://"):
            raise RuntimeError("HTTP does not redirect to HTTPS")
        return "HTTPS, HSTS, redirect and security headers"

    def protected() -> str:
        s.call("GET", "/research", 401)
        return "401 without a token"

    def search() -> str:
        params = {"q": args.ticker, "exchanges": args.market}
        found = s.call("GET", "/securities/search", headers=alice.headers, params=params).json()
        if args.ticker not in [r["symbol"] for r in found["results"]]:
            raise RuntimeError(f"{args.ticker} not found")
        return f"{args.ticker} found on {args.market}"

    def research() -> str:
        body = {"ticker": args.ticker, "market": args.market, "analysis_period": "1Y"}
        started = s.call("POST", "/research", 202, headers=alice.headers, json=body).json()
        task["id"] = started["task_id"]
        end = time.monotonic() + RUN_TIMEOUT_SECONDS
        while time.monotonic() < end:
            view = s.call("GET", f"/research/{task['id']}/status", headers=alice.headers).json()
            if view["overall_status"] in ("completed", "partial"):
                agents = ", ".join(f"{a['name']} {a['status']}" for a in view["agents"])
                return f"{view['overall_status']}: {agents}"
            if view["overall_status"] == "failed":
                raise RuntimeError(f"the run failed: {view['error']}")
            time.sleep(3)
        raise RuntimeError(f"not finished after {RUN_TIMEOUT_SECONDS} s")

    def download() -> str:
        sizes = []
        for kind, start in (("pdf", b"%PDF"), ("md", b"#")):
            r = s.call(
                "GET",
                f"/research/{task['id']}/report",
                headers=alice.headers,
                params={"format": kind},
            )
            if not r.content.startswith(start):
                raise RuntimeError(f"not a {kind} file")
            sizes.append(f"{kind} {len(r.content) // 1024} KB")
        return ", ".join(sizes)

    def isolation() -> str:
        for path in ("", "/status", "/summary", "/report?format=md"):
            s.call("GET", f"/research/{task['id']}{path}", 404, headers=bob.headers)
        if s.call("GET", "/research", headers=bob.headers).json()["total"] != 0:
            raise RuntimeError("another account's history is visible")
        return "the second account gets 404 everywhere"

    if not s.step("health", health):
        return 1
    s.step("HTTPS and headers", transport)
    s.step("protected endpoints", protected)
    opened = [a for a in (alice, bob) if s.step("sign up and log in", a.open)]
    if len(opened) == 2:
        s.step("search", search)
        if s.step("full research run", research):
            s.step("report downloads", download)
            s.step("isolation between users", isolation)
    for account in opened:
        s.step("delete test account", account.delete)
    print("all checks passed" if not s.failed else f"{s.failed} checks FAILED")
    return 1 if s.failed else 0


if __name__ == "__main__":
    sys.exit(main())
