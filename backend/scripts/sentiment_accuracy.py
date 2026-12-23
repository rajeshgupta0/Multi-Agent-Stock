"""Accuracy of the FinBERT sentiment labels on the small hand-labelled fixture set.

python -m scripts.sentiment_accuracy
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from app.agents.news_sentiment.finbert import SentimentScorer, get_finbert

FIXTURE = (
    Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "news" / "labelled_sentiment.json"
)


async def measure(scorer: SentimentScorer) -> tuple[int, int, list[str]]:
    """(correct, total, the wrong ones)"""
    items = json.loads(FIXTURE.read_text(encoding="utf-8"))["items"]
    scores = await scorer.score([i["text"] for i in items])
    wrong = [
        f"{item['text']}: labelled {item['label']}, model {score.label if score else 'none'}"
        for item, score in zip(items, scores, strict=True)
        if score is None or score.label != item["label"]
    ]
    return len(items) - len(wrong), len(items), wrong


async def main() -> None:
    scorer = get_finbert()
    if scorer is None:
        raise SystemExit("FinBERT is not available: pip install -e '.[ml]'")
    correct, total, wrong = await measure(scorer)
    print(f"FinBERT: {correct}/{total} correct ({correct / total:.1%})")
    print("\n".join(wrong))


if __name__ == "__main__":
    asyncio.run(main())
