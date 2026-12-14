"""Per-provider circuit breaker.

After `failure_threshold` consecutive failures (provider unreachable / error) the circuit
opens and the provider is skipped for `open_seconds`; then one trial call is allowed
(half-open). A success closes it again; a failure re-opens it. "No data" answers count as
successes: the provider is reachable. State is per process (one breaker per provider name).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

import structlog

logger = structlog.get_logger(__name__)

FAILURE_THRESHOLD = 5
OPEN_SECONDS = 60.0

State = Literal["closed", "open", "half_open"]


@dataclass
class CircuitBreaker:
    name: str
    failure_threshold: int = FAILURE_THRESHOLD
    open_seconds: float = OPEN_SECONDS
    failures: int = 0
    opened_at: float | None = None
    last_failure: str | None = None
    last_failure_at: datetime | None = None
    last_success_at: datetime | None = None
    _clock: object = field(default=time.monotonic, repr=False)

    def _now(self) -> float:
        clock = self._clock
        return float(clock()) if callable(clock) else time.monotonic()

    @property
    def state(self) -> State:
        if self.opened_at is None:
            return "closed"
        if self._now() - self.opened_at >= self.open_seconds:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        return self.state != "open"

    def retry_after(self) -> float:
        if self.opened_at is None:
            return 0.0
        return max(0.0, self.open_seconds - (self._now() - self.opened_at))

    def record_success(self) -> None:
        if self.opened_at is not None:
            logger.info("circuit_closed", provider=self.name)
        self.failures = 0
        self.opened_at = None
        self.last_success_at = datetime.now(UTC)

    def record_failure(self, reason: str) -> None:
        self.failures += 1
        self.last_failure = reason[:200]
        self.last_failure_at = datetime.now(UTC)
        if self.state == "half_open" or self.failures >= self.failure_threshold:
            if self.state != "open":
                logger.warning(
                    "circuit_opened",
                    provider=self.name,
                    failures=self.failures,
                    reason=self.last_failure,
                )
            self.opened_at = self._now()

    def snapshot(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "state": self.state,
            "consecutive_failures": self.failures,
            "retry_after_seconds": round(self.retry_after(), 1),
            "last_failure": self.last_failure,
            "last_failure_at": self.last_failure_at.isoformat() if self.last_failure_at else None,
            "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
        }


_breakers: dict[str, CircuitBreaker] = {}


def breaker(name: str) -> CircuitBreaker:
    found = _breakers.get(name)
    if found is None:
        found = _breakers[name] = CircuitBreaker(name)
    return found


def all_breakers() -> list[CircuitBreaker]:
    return [_breakers[k] for k in sorted(_breakers)]


def reset_breakers() -> None:
    _breakers.clear()
