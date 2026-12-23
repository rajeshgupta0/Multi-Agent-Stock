"""FinBERT (ProsusAI/finbert) sentiment on headline + description, CPU inference.

`transformers` and `torch` are an optional extra (`pip install -e ".[ml]"`). Without them, or
with FINBERT_ENABLED=false, `get_finbert()` returns None and the agent records the gap. The
model is downloaded once from Hugging Face into the local cache (HF_HOME) and reused.
"""

from __future__ import annotations

import asyncio
import threading
from functools import lru_cache
from typing import Any, Protocol

import structlog

from app.agents.news_sentiment.schemas import FinbertScores
from app.core.config import get_settings

logger = structlog.get_logger(__name__)

MAX_TOKENS = 256  # headline + description fit comfortably; longer text is truncated


class SentimentScorer(Protocol):
    name: str

    async def score(self, texts: list[str]) -> list[FinbertScores | None]: ...


def _to_scores(result: Any) -> FinbertScores | None:
    """transformers returns [{label, score}, ...] for each text (top_k=None)."""
    rows = result if isinstance(result, list) else [result]
    probs: dict[str, float] = {}
    for row in rows:
        label = str(row.get("label", "")).lower()
        if label in ("positive", "negative", "neutral"):
            probs[label] = round(float(row.get("score", 0.0)), 6)
    if len(probs) != 3:
        return None
    best = max(probs, key=lambda k: probs[k])
    return FinbertScores(label=best, probabilities=probs)  # type: ignore[arg-type]


class TransformersFinbert:
    name = "finbert"

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._pipeline: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._pipeline is None:
                from transformers import pipeline  # optional dependency, imported lazily

                logger.info("finbert_loading", model=self.model_name)
                self._pipeline = pipeline(
                    "text-classification",
                    model=self.model_name,
                    tokenizer=self.model_name,
                    top_k=None,
                    device=-1,  # CPU
                )
            return self._pipeline

    def _score_sync(self, texts: list[str]) -> list[FinbertScores | None]:
        pipe = self._load()
        results = pipe(texts, truncation=True, max_length=MAX_TOKENS, batch_size=16)
        return [_to_scores(r) for r in results]

    async def score(self, texts: list[str]) -> list[FinbertScores | None]:
        if not texts:
            return []
        return await asyncio.to_thread(self._score_sync, texts)


def finbert_unavailable_reason() -> str | None:
    settings = get_settings()
    if settings.sentiment_engine == "llm":
        return "FinBERT not used (SENTIMENT_ENGINE=llm)"
    if not settings.FINBERT_ENABLED:
        return "FinBERT disabled (FINBERT_ENABLED=false)"
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except ImportError:
        return "FinBERT not installed (pip install -e '.[ml]' adds transformers and torch)"
    return None


@lru_cache
def get_finbert() -> SentimentScorer | None:
    reason = finbert_unavailable_reason()
    if reason:
        logger.info("finbert_unavailable", reason=reason)
        return None
    return TransformersFinbert(get_settings().FINBERT_MODEL)
