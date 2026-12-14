"""Deterministic event detection and amount extraction (no LLM needed).

Used on their own when no LLM is configured, and as a cross-check when one is: an LLM event
type is kept only if it is in the taxonomy, and conflicting deal values are also detected by
comparing the amounts that appear in each source's own text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.agents.news_sentiment.schemas import EVENT_TYPES, NewsArticleIn

# Order matters only for display; an article can carry several event types.
EVENT_RULES: dict[str, re.Pattern[str]] = {
    "earnings_results": re.compile(
        r"\b(results?|earnings|quarterly|Q[1-4]\b|net profit|net income|revenue (?:rose|fell|grew|declined)"
        r"|profit (?:rose|fell|jumps?|drops?)|EPS|10-Q|10-K|annual report)\b",
        re.IGNORECASE,
    ),
    "guidance": re.compile(r"\b(guidance|outlook|forecasts?)\b", re.IGNORECASE),
    "acquisition_merger": re.compile(
        r"\b(acquir(?:e|es|ed|ing)|acquisition|merger|merges?|takeover|buyout|stake (?:purchase|sale)"
        r"|(?:to|agrees? to|will) buy|buys)\b",
        re.IGNORECASE,
    ),
    "partnership_contract": re.compile(
        r"\b(partner(?:s|ship)?|contract|deal with|agreement|wins? (?:an? )?(?:order|deal|contract)"
        r"|collaborat(?:e|ion)|alliance|signs?)\b",
        re.IGNORECASE,
    ),
    "product_launch": re.compile(
        r"\b(launch(?:es|ed)?|unveil(?:s|ed)?|introduc(?:es|ed)|rolls? out|new (?:product|platform|service))\b",
        re.IGNORECASE,
    ),
    "management_change": re.compile(
        r"\b(CEO|CFO|COO|chair(?:man|person)?|managing director|appoint(?:s|ed|ment)?|resign(?:s|ed|ation)?"
        r"|steps? down)\b",
        re.IGNORECASE,
    ),
    "regulatory_legal": re.compile(
        r"\b(SEBI|SEC\b|regulator|lawsuit|sues?|sued|court|probe|investigation|penalty|fine[ds]?"
        r"|settlement|antitrust|compliance|litigation)\b",
        re.IGNORECASE,
    ),
    "dividend_buyback": re.compile(
        r"\b(dividend|buy-?back|share repurchase|repurchase)\b", re.IGNORECASE
    ),
    "credit_rating": re.compile(
        r"\b(credit rating|ratings? (?:upgrade|downgrade|outlook)|Moody'?s|Fitch|S&P Global Ratings"
        r"|CRISIL|ICRA|CARE Ratings)\b",
        re.IGNORECASE,
    ),
    "layoffs_restructuring": re.compile(
        r"\b(layoffs?|lay off|job cuts?|cuts? jobs|restructur(?:e|ing)|retrench(?:ment)?|downsiz(?:e|ing))\b",
        re.IGNORECASE,
    ),
}
if set(EVENT_RULES) | {"other"} != set(EVENT_TYPES):  # keep rules and taxonomy in sync
    raise RuntimeError("EVENT_RULES does not match the event taxonomy")


def article_text(a: NewsArticleIn) -> str:
    return " ".join(x for x in (a.headline, a.description, a.content_snippet) if x)


def detect_events(a: NewsArticleIn) -> list[str]:
    text = article_text(a)
    found = [name for name, rx in EVENT_RULES.items() if rx.search(text)]
    return found or ["other"]


def reliability(a: NewsArticleIn) -> str:
    """high: official announcement / regulatory filing; medium: news naming the company
    (relevance ≥ 0.8); low: news matched only by an ambiguous alias or a company feed."""
    if a.source_type != "news":
        return "high"
    return "medium" if a.relevance_score >= 0.8 else "low"


# ------------------------------------------------------------------ amounts

_CURRENCY = {
    "$": "USD",
    "us$": "USD",
    "usd": "USD",
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}
_SCALE = {
    "thousand": 1e3,
    "lakh": 1e5,
    "lakhs": 1e5,
    "million": 1e6,
    "mn": 1e6,
    "m": 1e6,
    "crore": 1e7,
    "crores": 1e7,
    "cr": 1e7,
    "billion": 1e9,
    "bn": 1e9,
    "b": 1e9,
    "trillion": 1e12,
    "tn": 1e12,
}
AMOUNT = re.compile(
    r"(?P<cur>US\$|\$|₹|€|£|\bRs\.?|\bINR|\bUSD|\bEUR|\bGBP)\s?"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s?(?P<scale>thousand|lakhs?|million|mn|crores?|cr|billion|bn|trillion|tn|[mb])\b)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Amount:
    raw: str
    currency: str
    value: float


def extract_amounts(text: str) -> list[Amount]:
    out: list[Amount] = []
    for m in AMOUNT.finditer(text):
        currency = _CURRENCY[m.group("cur").lower()]
        value = float(m.group("num").replace(",", ""))
        scale = m.group("scale")
        if scale:
            value *= _SCALE[scale.lower()]
        out.append(Amount(m.group(0).strip(), currency, value))
    return out


def same_amount(a: float, b: float, tolerance: float = 0.01) -> bool:
    return abs(a - b) <= tolerance * max(abs(a), abs(b))
