"""System prompts, one Markdown file per agent, loaded at runtime."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)

# Phrases every system prompt must contain (checked by tests).
REQUIRED_RULES = (
    "Use only the data provided",
    "Do not calculate",
    "Do not predict prices",
    "No buy, sell or hold language",
    '"not available"',
)


def available_prompts() -> list[str]:
    return sorted(p.stem for p in PROMPT_DIR.glob("*.md"))


@lru_cache
def load_prompt(name: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    if not path.is_file() or path.parent != PROMPT_DIR:
        raise FileNotFoundError(f"no prompt named {name!r}")
    return _COMMENT.sub("", path.read_text(encoding="utf-8")).strip()
