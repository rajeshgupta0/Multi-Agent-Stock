"""A fake LLM transport for agent tests: replies come from a function of the prompt. No network."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.agents.news_sentiment.schemas import FinbertScores
from app.llm.client import LLMClient, TransportResponse

Responder = Callable[[str, str], str | dict[str, Any] | Exception]


@dataclass
class FunctionTransport:
    responder: Responder
    provider: str = "fake"
    calls: list[str] = field(default_factory=list)

    async def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float | None,
    ) -> TransportResponse:
        user = "\n".join(m["content"] for m in messages if m["role"] == "user")
        self.calls.append(user)
        reply = self.responder(system, user)
        if isinstance(reply, Exception):
            raise reply
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return TransportResponse(
            text=text, input_tokens=10, output_tokens=10, stop_reason="end_turn", model="fake-model"
        )


def fake_llm(responder: Responder) -> tuple[LLMClient, FunctionTransport]:
    t = FunctionTransport(responder)
    return LLMClient(t, "fake-model"), t


def articles_in(user: str) -> list[dict[str, Any]]:
    """The article list a judge_articles prompt carries."""
    return list(untrusted_payload(user.split("Articles:", 1)[1])["articles"])


def untrusted_payload(text: str) -> Any:
    """The JSON inside the first <untrusted_data> block of a prompt."""
    inner = text.split("<untrusted_data>", 1)[1].split("</untrusted_data>", 1)[0]
    return json.loads(inner)


@dataclass
class FakeFinbert:
    """Labels by keyword so tests are deterministic. Records every text it was asked to score."""

    name: str = "finbert"
    seen: list[str] = field(default_factory=list)
    fail: bool = False

    async def score(self, texts: list[str]) -> list[FinbertScores | None]:
        if self.fail:
            raise RuntimeError("model download failed")
        self.seen.extend(texts)
        out: list[FinbertScores | None] = []
        for t in texts:
            low = t.lower()
            if any(w in low for w in ("record", "wins", "rises", "jumps", "growth")):
                label, p = "positive", {"positive": 0.9, "negative": 0.04, "neutral": 0.06}
            elif any(w in low for w in ("falls", "probe", "loss", "cuts", "penalty")):
                label, p = "negative", {"positive": 0.05, "negative": 0.85, "neutral": 0.10}
            else:
                label, p = "neutral", {"positive": 0.2, "negative": 0.15, "neutral": 0.65}
            out.append(FinbertScores(label=label, probabilities=p))  # type: ignore[arg-type]
        return out
