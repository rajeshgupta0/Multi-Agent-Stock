"""Agent error classification for the Supervisor (Module 7).

The Supervisor never analyses data itself (CLAUDE.md rule 14). When an agent fails it only needs
to know WHAT KIND of failure it was, to decide whether a retry can help:

| kind              | examples                                                   | retry           |
|-------------------|------------------------------------------------------------|-----------------|
| transient         | timeout, network error, HTTP 429 / 5xx, provider down      | yes (max limit) |
| invalid_output    | output failed Pydantic validation (e.g. bad LLM JSON)      | at most once    |
| empty_output      | agent "completed" with no metrics and no findings          | at most once    |
| invalid_input     | bad ticker / market, symbol not found                      | no              |
| data_unavailable  | provider has no data for this company                      | no (unavailable)|
| internal          | bug / unexpected exception                                 | no              |

Messages are sanitised: no stack traces, and nothing that looks like a key or token.
"""

from __future__ import annotations

import asyncio
import re
from typing import Literal

import httpx
from pydantic import ValidationError

from app.agents.common.runtime import AgentInputError
from app.core.errors import AppError
from app.llm.client import LLMTransportError, LLMValidationError
from app.providers.base import (
    ProviderError,
    ProviderNoDataError,
    ProviderNotSupportedError,
    ProviderUnavailableError,
)

ErrorKind = Literal[
    "transient", "invalid_output", "empty_output", "invalid_input", "data_unavailable", "internal"
]
RETRYABLE: frozenset[str] = frozenset({"transient", "invalid_output", "empty_output"})
# invalid / empty output: retrying a deterministic agent rarely helps, an LLM step sometimes does
RETRY_ONCE: frozenset[str] = frozenset({"invalid_output", "empty_output"})

MAX_MESSAGE = 300
_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)?"
    r"|(api[_-]?key|token|secret|password|authorization)\s*[=:]\s*\S+)",
    re.IGNORECASE,
)


def sanitize(message: str) -> str:
    """One line, secrets redacted, bounded length."""
    first = message.strip().splitlines()[0] if message.strip() else ""
    return _SECRET.sub("[redacted]", first)[:MAX_MESSAGE]


class AgentError(Exception):
    """A classified agent failure."""

    def __init__(self, agent: str, kind: ErrorKind, message: str, retryable: bool | None = None):
        self.agent = agent
        self.kind: ErrorKind = kind
        self.message = sanitize(message)
        self.retryable = kind in RETRYABLE if retryable is None else retryable
        super().__init__(f"{agent}: {kind}: {self.message}")

    @property
    def max_retries_for_kind(self) -> int | None:
        """1 for invalid/empty output, 0 for non-retryable kinds, None = the general limit."""
        if not self.retryable:
            return 0
        return 1 if self.kind in RETRY_ONCE else None

    def to_dict(self, attempt: int, at: str) -> dict[str, object]:
        return {
            "kind": self.kind,
            "message": self.message,
            "retryable": self.retryable,
            "attempt": attempt,
            "at": at,
        }


def _status_kind(status: int) -> ErrorKind:
    if status == 429 or status >= 500:
        return "transient"
    if status == 404:
        return "data_unavailable"
    if status in (400, 422):
        return "invalid_input"
    return "internal"


def classify_exception(exc: BaseException, agent: str) -> AgentError:
    """Map an exception raised while running `agent` to an AgentError."""
    if isinstance(exc, AgentError):
        return exc
    name = type(exc).__name__
    # timeouts first: asyncio.TimeoutError is TimeoutError on 3.11+
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        return AgentError(agent, "transient", f"timed out ({name})")
    if isinstance(exc, AgentInputError):
        kind: ErrorKind = "invalid_input"
        return AgentError(agent, kind, f"{exc.code}: {exc.message}")
    if isinstance(exc, ProviderNoDataError):
        return AgentError(agent, "data_unavailable", str(exc))
    if isinstance(exc, ProviderNotSupportedError):
        return AgentError(agent, "data_unavailable", str(exc))
    if isinstance(exc, ProviderUnavailableError):
        return AgentError(agent, "transient", str(exc))
    if isinstance(exc, ProviderError):
        return AgentError(agent, "transient", str(exc))
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return AgentError(agent, _status_kind(status), f"HTTP {status} from provider")
    if isinstance(exc, (httpx.TransportError, ConnectionError)):
        return AgentError(agent, "transient", f"network error ({name})")
    if isinstance(exc, AppError):
        kind = _status_kind(exc.status_code)
        if exc.code in ("SECURITY_NOT_FOUND", "VALIDATION_ERROR", "CURRENCY_MISMATCH"):
            kind = "invalid_input"
        return AgentError(agent, kind, f"{exc.code}: {exc.message}")
    if isinstance(exc, (ValidationError, LLMValidationError)):
        return AgentError(agent, "invalid_output", f"output failed validation ({name})")
    if isinstance(exc, LLMTransportError):
        return AgentError(agent, "transient", f"LLM call failed ({name})")
    return AgentError(agent, "internal", f"unexpected {name}: {exc}")
