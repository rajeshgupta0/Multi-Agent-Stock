"""Guardrails on LLM text: the model may only restate numbers it was given.

`assert_no_new_numbers()` extracts every number from the text and checks it against the
allowed values (the computed metrics plus any dates, periods and thresholds passed in).
`narrate()` wraps an LLM call: generate → check → regenerate once with feedback → fall back to
deterministic template text.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

import structlog
from pydantic import BaseModel, Field

from app.llm.client import LLMClient, LLMError

logger = structlog.get_logger(__name__)

MINUS_SIGN = "−"  # typographic minus, as LLMs often write it
DEFAULT_TOLERANCE = 0.01  # 1% relative, for rounding ("12.5%" for 0.12467)

_SCALE_WORDS: dict[str, float] = {
    "thousand": 1e3,
    "k": 1e3,
    "lakh": 1e5,
    "lakhs": 1e5,
    "lac": 1e5,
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
    "t": 1e12,
}

# ISO dates and month-year/period tokens are not "numbers" for this check.
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+Z?)?\b")
_PERIOD_TOKEN = re.compile(r"(?<![\w.])\d+(?:Y|M|W|D|d|wk|mo|y|m)\b")
_MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
# "Dec 2025", "5 Dec 2025", "December 5, 2025"
_MONTH_DATE = re.compile(
    rf"\b(?:\d{{1,2}}\s)?{_MONTHS}\s(?:\d{{1,2}},?\s)?\d{{4}}\b", re.IGNORECASE
)
_FISCAL = re.compile(r"\b(?:FY|Q[1-4])\s?\d{2,4}\b", re.IGNORECASE)
_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.])"  # not part of an identifier like SMA50
    r"(?P<sign>[-−+])?"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
    r"(?P<pct>\s?%)?"
    r"(?:\s?(?P<scale>thousand|lakhs?|lac|million|mn|crores?|cr|billion|bn|trillion|tn|[kKmMbBtT])\b)?"
)


@dataclass
class GuardrailResult:
    ok: bool
    violations: list[str] = field(default_factory=list)
    checked: int = 0


def _close(a: float, b: float, tolerance: float) -> bool:
    if a == b:
        return True
    scale = max(abs(a), abs(b))
    return abs(a - b) <= tolerance * scale + 1e-9


def extract_numbers(text: str) -> list[tuple[str, float]]:
    """(matched text, value) pairs, with scale words applied. Dates/periods are skipped."""
    cleaned = _DATE.sub(" ", text)
    cleaned = _MONTH_DATE.sub(" ", cleaned)
    cleaned = _FISCAL.sub(" ", cleaned)
    cleaned = _PERIOD_TOKEN.sub(" ", cleaned)
    out: list[tuple[str, float]] = []
    for m in _NUMBER.finditer(cleaned):
        raw = m.group(0).strip()
        value = float(m.group("num").replace(",", ""))
        if m.group("sign") in ("-", MINUS_SIGN):
            value = -value
        scale = m.group("scale")
        if scale:
            value *= _SCALE_WORDS[scale.lower()]
        out.append((raw, value))
    return out


def assert_no_new_numbers(
    text: str,
    allowed_numbers: Iterable[float | None],
    tolerance: float = DEFAULT_TOLERANCE,
    *,
    allow_years: bool = False,
) -> GuardrailResult:
    """Flag any number in `text` that is not one of `allowed_numbers` (within `tolerance`).

    A percentage "12.5%" matches an allowed 12.5 or 0.125. Signs are ignored when comparing
    ("fell 3%" restating -0.03 is fine). Dates written as ISO dates or with a month name are
    not checked. Bare years are numbers like any other (pass them in, or `allow_years=True`):
    otherwise "could reach 2000" would slip through as a year.
    """
    allowed = [abs(float(a)) for a in allowed_numbers if a is not None and math.isfinite(float(a))]
    violations: list[str] = []
    found = extract_numbers(text)
    for raw, value in found:
        v = abs(value)
        if allow_years and float(v).is_integer() and 1900 <= v <= 2100 and "%" not in raw:
            continue
        candidates = [v]
        if "%" in raw:
            candidates.append(v / 100)
        if not any(_close(c, a, tolerance) for c in candidates for a in allowed):
            violations.append(raw)
    return GuardrailResult(ok=not violations, violations=violations, checked=len(found))


# ------------------------------------------------------------------ guarded narration


class NarrativeOutput(BaseModel):
    summary_text: str = Field(description="Plain-language explanation of the provided values only.")


@dataclass
class NarrationResult:
    text: str
    llm_used: bool
    warnings: list[str] = field(default_factory=list)
    attempts: int = 0


async def narrate(
    llm: LLMClient | None,
    *,
    system: str,
    user: str,
    allowed_numbers: Iterable[float | None],
    template_text: str,
    tolerance: float = DEFAULT_TOLERANCE,
) -> NarrationResult:
    """LLM summary that passes the number guardrail, else the deterministic template."""
    if llm is None:
        return NarrationResult(template_text, llm_used=False)
    allowed = list(allowed_numbers)
    prompt = user
    warnings: list[str] = []
    for attempt in (1, 2):
        try:
            result = await llm.complete_structured(system, prompt, NarrativeOutput)
        except LLMError as exc:
            logger.warning("narration_llm_failed", error=str(exc))
            warnings.append(f"LLM unavailable ({type(exc).__name__}); template text used.")
            return NarrationResult(
                template_text, llm_used=False, warnings=warnings, attempts=attempt
            )
        text = result.value.summary_text.strip()
        check = assert_no_new_numbers(text, allowed, tolerance)
        if check.ok and text:
            return NarrationResult(text, llm_used=True, warnings=warnings, attempts=attempt)
        logger.warning("narration_guardrail_violation", attempt=attempt, numbers=check.violations)
        prompt = (
            f"{user}\n\nYour previous summary contained numbers that are not in the provided "
            f"data: {', '.join(check.violations) or '(empty summary)'}. Rewrite it using only "
            "numbers that appear in the data above, or no numbers at all."
        )
    warnings.append("LLM summary introduced numbers not in the data; template text used.")
    return NarrationResult(template_text, llm_used=False, warnings=warnings, attempts=2)
