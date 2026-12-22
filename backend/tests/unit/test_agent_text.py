"""The agents' sentences agree with the values they describe, on real stored prices and on
constructed ones, and the News agent's labels match a small hand-labelled set."""

from __future__ import annotations

import os
import re

import pytest

from app.agents.common.schemas import SecurityRef
from app.agents.news_sentiment.finbert import get_finbert
from app.agents.technical.agent import TechnicalAgent
from app.agents.technical.schemas import Bar, TechnicalInput, TechnicalOutput
from scripts.sentiment_accuracy import measure
from scripts.verify_calculations import FIXTURES, load
from tests.unit.test_technical_agent import run, walk


async def stored(folder: str) -> TechnicalOutput:
    fx = load(FIXTURES / folder)
    sec = SecurityRef(
        symbol=fx.meta["symbol"], exchange=fx.meta["exchange"], currency=fx.meta["currency"]
    )
    bars = [
        Bar(date=d, open=c, high=c, low=c, close=c, volume=1)
        for d, c in zip(fx.dates, fx.close, strict=True)
    ]
    return await TechnicalAgent(None).run(
        TechnicalInput(security=sec, analysis_period="1Y", bars=bars, currency=sec.currency)
    )


def value(out: TechnicalOutput, name: str) -> float:
    m = out.metric(name)
    assert m is not None and m.value is not None, name
    return m.value


def check(out: TechnicalOutput) -> int:
    """Every above/below/zone sentence against the metrics; returns how many were checked."""
    text = " ".join([out.summary_text or "", *(f"{f.title}. {f.detail}" for f in out.findings)])
    close, checked = value(out, "close"), 0
    for rel, n, kind in re.findall(
        r"Close \([\d,.]+\) is (above|below) its (\d+)-day (SMA|EMA)", text
    ):
        average = value(out, f"{kind.lower()}_{n}")
        assert (close > average) == (rel == "above"), (rel, n, kind)
        checked += 1
    rsi = value(out, "rsi_14")
    assert ("overbought zone (" in text) == (rsi > 70)
    assert ("oversold zone (" in text) == (rsi < 30)
    macd = re.search(r"MACD line \([-\d,.]+\) is (above|below)", text)
    assert macd is not None
    assert (value(out, "macd_line") > value(out, "macd_signal")) == (macd[1] == "above")
    cross = re.search(r"SMA50 is (above|below) SMA200", text)
    if cross:
        assert (value(out, "sma_50") > value(out, "sma_200")) == (cross[1] == "above")
    return checked + 2


@pytest.mark.parametrize("folder", ["NSE_INFY", "NASDAQ_AAPL"])
async def test_text_matches_values_on_real_prices(folder: str) -> None:
    assert check(await stored(folder)) >= 5


@pytest.mark.parametrize("seed", range(8))
async def test_text_matches_values_on_rising_and_falling_series(seed: int) -> None:
    drift = 0.004 if seed % 2 else -0.004
    assert check(await run(walk(260, seed=seed, drift=drift))) >= 5


@pytest.mark.skipif(os.environ.get("LIVE_TESTS") != "1", reason="loads the FinBERT model")
async def test_sentiment_accuracy_on_the_labelled_set() -> None:
    scorer = get_finbert()
    if scorer is None:
        pytest.skip("FinBERT is not installed")
    correct, total, wrong = await measure(scorer)
    print(f"FinBERT accuracy: {correct}/{total}")
    assert correct / total >= 0.8, wrong
