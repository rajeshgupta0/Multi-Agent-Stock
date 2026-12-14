"""LLM client (scripted fake transport — no network), guardrails, guarded narration, prompts."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.llm.client import (
    AnthropicTransport,
    LLMClient,
    LLMRefusalError,
    LLMTransportError,
    LLMValidationError,
    TransportResponse,
    get_llm_client,
)
from app.llm.guardrails import assert_no_new_numbers, extract_numbers, narrate
from app.llm.prompts import REQUIRED_RULES, available_prompts, load_prompt


@dataclass
class ScriptedTransport:
    """Returns the scripted replies in order and records what it was sent."""

    replies: list[str | Exception]
    provider: str = "fake"
    stop_reason: str = "end_turn"
    calls: list[dict[str, object]] = field(default_factory=list)

    async def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float | None,
    ) -> TransportResponse:
        self.calls.append(
            {"system": system, "messages": [dict(m) for m in messages], "temperature": temperature}
        )
        reply = self.replies[len(self.calls) - 1]
        if isinstance(reply, Exception):
            raise reply
        return TransportResponse(
            text=reply,
            input_tokens=100,
            output_tokens=20,
            stop_reason=self.stop_reason,
            model="fake-model",
        )


class Verdict(BaseModel):
    label: str
    score: float


# ------------------------------------------------------------------ client


async def test_valid_json_first_time_and_usage_recorded() -> None:
    t = ScriptedTransport(['{"label": "ok", "score": 0.5}'])
    client = LLMClient(t, "fake-model")
    result = await client.complete_structured("sys", "user", Verdict)
    assert result.value == Verdict(label="ok", score=0.5)
    assert result.attempts == 1
    assert (client.usage.calls, client.usage.input_tokens, client.usage.output_tokens) == (
        1,
        100,
        20,
    )
    system = str(t.calls[0]["system"])
    assert system.startswith("sys") and "JSON Schema" in system and '"score"' in system
    assert t.calls[0]["temperature"] == 0.2


async def test_retries_once_with_the_validation_error() -> None:
    t = ScriptedTransport(
        ["Sure! here you go: not json", '```json\n{"label": "x", "score": 1}\n```']
    )
    client = LLMClient(t, "fake-model")
    result = await client.complete_structured("sys", "user", Verdict)
    assert result.value.label == "x" and result.attempts == 2
    retry_messages = t.calls[1]["messages"]
    assert isinstance(retry_messages, list) and len(retry_messages) == 3
    assert retry_messages[1] == {"role": "assistant", "content": "Sure! here you go: not json"}
    assert "Validation error" in retry_messages[2]["content"]
    assert client.usage.calls == 2 and result.usage.input_tokens == 200


async def test_schema_mismatch_is_retried_and_then_fails() -> None:
    t = ScriptedTransport(['{"label": "x"}', '{"score": "high"}'])
    with pytest.raises(LLMValidationError):
        await LLMClient(t, "m").complete_structured("sys", "user", Verdict)
    assert len(t.calls) == 2  # exactly one retry


async def test_refusal_and_transport_errors_raise_llm_errors() -> None:
    t = ScriptedTransport(['{"label": "x", "score": 1}'], stop_reason="refusal")
    with pytest.raises(LLMRefusalError):
        await LLMClient(t, "m").complete_structured("sys", "user", Verdict)
    t2 = ScriptedTransport([LLMTransportError("rate limited")])
    with pytest.raises(LLMTransportError):
        await LLMClient(t2, "m").complete_structured("sys", "user", Verdict)


def _settings(**kw: object) -> Settings:
    return Settings(_env_file=None, JWT_SECRET="x" * 32, **kw)  # type: ignore[arg-type]


def test_no_key_means_no_client() -> None:
    assert get_llm_client(_settings(LLM_API_KEY=None)) is None
    assert get_llm_client(_settings(LLM_API_KEY=SecretStr("   "))) is None
    assert get_llm_client(_settings(LLM_API_KEY=SecretStr("k"), LLM_PROVIDER="unknown")) is None


def test_anthropic_client_built_from_settings() -> None:
    client = get_llm_client(
        _settings(LLM_API_KEY=SecretStr("sk-test"), LLM_MODEL="claude-opus-5-5")
    )
    assert client is not None and client.model == "claude-opus-5-5"
    assert isinstance(client.transport, AnthropicTransport) and client.provider == "anthropic"


# ------------------------------------------------------------------ guardrails


def test_extract_numbers_handles_formats() -> None:
    found = dict(
        extract_numbers(
            "Revenue rose to 1,23,456.5 and margin was 12.5%; debt −3 crore, cap $4.2 billion."
        )
    )
    assert found["1,23,456.5"] == 123456.5
    assert found["12.5%"] == 12.5
    assert found["−3 crore"] == -3e7
    assert found["4.2 billion"] == 4.2e9


def test_dates_periods_and_identifiers_are_not_numbers() -> None:
    values = [
        v for _, v in extract_numbers("On 2026-01-05 over the 1Y period in FY2025 the SMA50 rose")
    ]
    assert values == []


def test_guardrail_allows_provided_numbers_with_rounding() -> None:
    allowed = [0.12467, 1156.0, 4682562928640.0]
    text = (
        "The return was 12.5%, the last close was 1,156 and market cap about "
        "4.68 trillion as of Dec 2025."
    )
    result = assert_no_new_numbers(text, allowed)
    assert result.ok, result.violations


def test_guardrail_catches_invented_numbers() -> None:
    result = assert_no_new_numbers(
        "Close was 1156 and the stock could reach 1500 (a 30% upside).", [1156.0]
    )
    assert not result.ok
    assert result.violations == ["1500", "30%"]


def test_bare_years_are_checked_unless_allowed() -> None:
    assert assert_no_new_numbers("It could reach 2000.", [1156.0]).violations == ["2000"]
    assert assert_no_new_numbers("Data since 2021.", [2021]).ok
    assert assert_no_new_numbers("Data since 2021.", [], allow_years=True).ok
    assert assert_no_new_numbers("Reported on 31 March 2025 and Dec 5, 2025.", []).ok


def test_thresholds_can_be_passed_in() -> None:
    text = "Price is above its 50-day average."
    assert not assert_no_new_numbers(text, []).ok
    assert assert_no_new_numbers(text, [50]).ok


async def test_narrate_without_llm_uses_template() -> None:
    result = await narrate(
        None, system="s", user="u", allowed_numbers=[1.0], template_text="Template."
    )
    assert (result.text, result.llm_used) == ("Template.", False)


async def test_narrate_regenerates_once_then_falls_back() -> None:
    bad = json.dumps({"summary_text": "Close was 1156; expect 2000 soon."})
    good = json.dumps({"summary_text": "The last close was 1156."})
    t = ScriptedTransport([bad, good])
    result = await narrate(
        LLMClient(t, "m"), system="s", user="u", allowed_numbers=[1156.0], template_text="T"
    )
    assert result.llm_used and result.text == "The last close was 1156." and result.attempts == 2
    assert "2000" in str(t.calls[1]["messages"])

    t2 = ScriptedTransport([bad, bad])
    fallback = await narrate(
        LLMClient(t2, "m"), system="s", user="u", allowed_numbers=[1156.0], template_text="T"
    )
    assert (fallback.text, fallback.llm_used) == ("T", False)
    assert any("template text used" in w for w in fallback.warnings)


async def test_narrate_falls_back_when_llm_errors() -> None:
    t = ScriptedTransport([LLMTransportError("down")])
    result = await narrate(
        LLMClient(t, "m"), system="s", user="u", allowed_numbers=[], template_text="T"
    )
    assert (result.text, result.llm_used) == ("T", False) and result.warnings


# ------------------------------------------------------------------ prompts


def test_every_prompt_states_the_rules() -> None:
    names = available_prompts()
    assert set(names) == {"fundamental", "technical", "news", "risk", "supervisor"}
    for name in names:
        text = load_prompt(name)
        assert "<!--" not in text
        for rule in REQUIRED_RULES:
            assert rule in text, (name, rule)


def test_unknown_prompt() -> None:
    with pytest.raises(FileNotFoundError):
        load_prompt("../secrets")
