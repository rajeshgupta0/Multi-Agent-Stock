"""Provider-agnostic LLM client for structured (JSON) output.

`LLMClient.complete_structured()` asks the model for a JSON object matching a Pydantic model,
validates it, and on a validation failure retries once, showing the model the validation error.
The provider sits behind `LLMTransport`; Anthropic is implemented first. Token usage is
recorded per call and cumulatively.

If no API key is configured, `get_llm_client()` returns None and agents fall back to
deterministic template text (`llm_used = false`).
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, Generic, Protocol, TypeVar

import structlog
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings

logger = structlog.get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

DEFAULT_MAX_TOKENS = 16000


# ------------------------------------------------------------------ errors


class LLMError(Exception):
    """Base class for LLM failures. Callers fall back to template text on any of these."""


class LLMTransportError(LLMError):
    """The provider call failed (network, rate limit, auth, server error)."""


class LLMRefusalError(LLMError):
    """The model declined the request."""


class LLMValidationError(LLMError):
    """The model did not produce valid JSON for the schema, even after a retry."""


class LLMBudgetExceededError(LLMError):
    """The per-task token budget is used up; callers fall back to template text."""


# ------------------------------------------------------------------ transport


@dataclass(frozen=True)
class TransportResponse:
    text: str
    input_tokens: int
    output_tokens: int
    stop_reason: str | None
    model: str


class LLMTransport(Protocol):
    """One provider call. `messages` alternate user/assistant: [{"role", "content": str}]."""

    provider: str

    async def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float | None,
    ) -> TransportResponse: ...


# Models that no longer accept sampling parameters (temperature/top_p/top_k → HTTP 400).
_NO_SAMPLING_PREFIXES = (
    "claude-opus-5",
    "claude-sonnet-5",
    "claude-haiku-5",
    "claude-fable",
    "claude-mythos",
    "claude-opus-4-7",
    "claude-opus-4-8",
)
# Models that support the server-side refusal fallback ("fallbacks": "default").
_FALLBACK_MODELS = (
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
)
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicTransport:
    provider = "anthropic"

    def __init__(self, api_key: str, model: str, *, timeout_seconds: float = 120.0) -> None:
        import anthropic  # imported lazily: only needed when a key is configured

        self._anthropic = anthropic
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, timeout=timeout_seconds, max_retries=2
        )
        self.model = model

    async def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float | None,
    ) -> TransportResponse:
        anthropic = self._anthropic
        # temperature is intentionally not sent: current Claude models reject sampling
        # parameters, and the installed SDK no longer exposes them.
        _ = temperature
        response: Any
        try:
            if self.model in _FALLBACK_MODELS:
                # On a safety decline the API re-runs the request on a fallback model
                # instead of failing (server-side refusal fallback).
                response = await self._client.beta.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=messages,  # type: ignore[arg-type]
                    betas=[_FALLBACK_BETA],
                    fallbacks="default",
                )
            else:
                response = await self._client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=messages,  # type: ignore[arg-type]
                )
        except anthropic.RateLimitError as exc:
            raise LLMTransportError("rate limited by the LLM provider") from exc
        except anthropic.AuthenticationError as exc:
            raise LLMTransportError("LLM API key was rejected") from exc
        except anthropic.APIStatusError as exc:
            raise LLMTransportError(f"LLM provider returned HTTP {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMTransportError("could not reach the LLM provider") from exc

        text = "".join(
            str(getattr(b, "text", ""))
            for b in response.content
            if getattr(b, "type", None) == "text"
        )
        return TransportResponse(
            text=text,
            input_tokens=int(response.usage.input_tokens or 0),
            output_tokens=int(response.usage.output_tokens or 0),
            stop_reason=response.stop_reason,
            model=response.model,
        )


# ------------------------------------------------------------------ client


@dataclass
class LLMUsage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # only when prices are configured

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, r: TransportResponse, cost: float | None = None) -> None:
        self.calls += 1
        self.input_tokens += r.input_tokens
        self.output_tokens += r.output_tokens
        if cost is not None:
            self.cost_usd = round((self.cost_usd or 0.0) + cost, 6)


@dataclass(frozen=True)
class LLMPricing:
    input_per_mtok: float
    output_per_mtok: float

    def cost(self, r: TransportResponse) -> float:
        return (r.input_tokens * self.input_per_mtok + r.output_tokens * self.output_per_mtok) / 1e6


@dataclass
class StructuredResult(Generic[T]):
    value: T
    attempts: int
    usage: LLMUsage = field(default_factory=LLMUsage)


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def _extract_json(text: str) -> Any:
    candidate = text.strip()
    m = _FENCE.match(candidate)
    if m:
        candidate = m.group(1)
    if not candidate.startswith("{"):
        start, end = candidate.find("{"), candidate.rfind("}")
        if start != -1 and end > start:
            candidate = candidate[start : end + 1]
    return json.loads(candidate)


def _schema_instructions(response_model: type[BaseModel]) -> str:
    schema = json.dumps(response_model.model_json_schema(), separators=(",", ":"))
    return (
        "\n\nRespond with ONLY a single JSON object that validates against this JSON Schema. "
        "No prose before or after it, no Markdown code fences.\n"
        f"JSON Schema: {schema}"
    )


class LLMClient:
    """One client per research task / agent run: `usage` and the token budget are per client."""

    def __init__(
        self,
        transport: LLMTransport,
        model: str,
        *,
        max_total_tokens: int | None = None,
        timeout_seconds: float | None = None,
        pricing: LLMPricing | None = None,
    ) -> None:
        self.transport = transport
        self.model = model
        self.usage = LLMUsage()
        self.max_total_tokens = max_total_tokens
        self.timeout_seconds = timeout_seconds
        self.pricing = pricing

    def remaining_tokens(self) -> int | None:
        if self.max_total_tokens is None:
            return None
        return max(0, self.max_total_tokens - self.usage.total_tokens)

    async def _call(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float | None,
    ) -> TransportResponse:
        remaining = self.remaining_tokens()
        if remaining is not None:
            if remaining < 1000:
                logger.warning(
                    "llm_budget_exhausted",
                    used=self.usage.total_tokens,
                    budget=self.max_total_tokens,
                )
                raise LLMBudgetExceededError("LLM token budget for this task is used up")
            max_tokens = min(max_tokens, remaining)
        call = self.transport.complete(
            system=system, messages=messages, max_tokens=max_tokens, temperature=temperature
        )
        if self.timeout_seconds is None:
            return await call
        try:
            return await asyncio.wait_for(call, self.timeout_seconds)
        except TimeoutError as exc:
            raise LLMTransportError(
                f"LLM call timed out after {self.timeout_seconds:.0f} s"
            ) from exc

    @property
    def provider(self) -> str:
        return self.transport.provider

    async def complete_structured(
        self,
        system: str,
        user: str,
        response_model: type[T],
        temperature: float = 0.2,
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> StructuredResult[T]:
        """Return a validated `response_model`. One retry with the validation error.

        `temperature` is passed to providers that accept it (current Claude models do not).
        """
        full_system = system + _schema_instructions(response_model)
        messages: list[dict[str, str]] = [{"role": "user", "content": user}]
        call_usage = LLMUsage()
        last_error = ""
        for attempt in (1, 2):
            response = await self._call(
                system=full_system,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            cost = self.pricing.cost(response) if self.pricing else None
            call_usage.add(response, cost)
            self.usage.add(response, cost)
            logger.info(
                "llm_call",
                provider=self.provider,
                model=response.model,
                attempt=attempt,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                cost_usd=round(cost, 6) if cost is not None else None,
                total_tokens_used=self.usage.total_tokens,
                stop_reason=response.stop_reason,
            )
            if response.stop_reason == "refusal":
                raise LLMRefusalError("the model declined to answer")
            try:
                value = response_model.model_validate(_extract_json(response.text))
                return StructuredResult(value=value, attempts=attempt, usage=call_usage)
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = str(exc)
                logger.warning("llm_invalid_json", attempt=attempt, error=last_error[:300])
                messages = [
                    *messages,
                    {"role": "assistant", "content": response.text or "(empty)"},
                    {
                        "role": "user",
                        "content": (
                            "Your previous reply was not valid for the required JSON Schema. "
                            f"Validation error: {last_error[:2000]}\n"
                            "Reply again with only the corrected JSON object."
                        ),
                    },
                ]
        raise LLMValidationError(f"invalid structured output after retry: {last_error[:500]}")


def get_llm_client(settings: Settings | None = None) -> LLMClient | None:
    """None when no key is configured or the provider is not supported."""
    settings = settings or get_settings()
    if settings.LLM_API_KEY is None or not settings.LLM_API_KEY.get_secret_value().strip():
        return None
    provider = settings.LLM_PROVIDER.strip().lower()
    pricing = (
        LLMPricing(settings.LLM_INPUT_PRICE_PER_MTOK, settings.LLM_OUTPUT_PRICE_PER_MTOK)
        if settings.LLM_INPUT_PRICE_PER_MTOK is not None
        and settings.LLM_OUTPUT_PRICE_PER_MTOK is not None
        else None
    )
    if provider == "anthropic":
        transport = AnthropicTransport(
            settings.LLM_API_KEY.get_secret_value(),
            settings.LLM_MODEL,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        )
        return LLMClient(
            transport,
            settings.LLM_MODEL,
            max_total_tokens=settings.LLM_MAX_TOKENS_PER_TASK,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS + 5,
            pricing=pricing,
        )
    logger.warning("llm_provider_not_supported", provider=provider)
    return None
