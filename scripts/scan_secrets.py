#!/usr/bin/env python3
"""Scan the repository for leaked credentials. Exit 1 if anything is found.

Checks tracked-looking source files (skips .env, dependencies, build output and local
tooling) for well-known key formats and for non-empty secret assignments in config files.
Values are never printed: findings show file, line and rule only.

    python scripts/scan_secrets.py [ROOT]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "dist", "build", "coverage", ".local",
    "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache", "htmlcov",
    "playwright-report", "test-results", "tess-nullbench",
}
# .env holds the developer's real local secrets and is git-ignored on purpose.
SKIP_FILES = {".env", "package-lock.json"}
TEXT_SUFFIXES = {
    ".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".json", ".yml", ".yaml", ".toml", ".ini",
    ".cfg", ".md", ".html", ".j2", ".conf", ".sh", ".env", ".example", ".txt", ".sql", ".css",
}
TEXT_NAMES = {"Dockerfile", "Makefile", ".env.example"}

RULES: dict[str, re.Pattern[str]] = {
    "anthropic_api_key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "openai_style_key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b"),
    "aws_access_key_id": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "slack_token": re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "private_key_block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    # KEY=value lines in env-style files where the key names a secret and a value is set.
    "env_secret_assignment": re.compile(
        r"^[ \t]*(?:export[ \t]+)?[A-Z0-9_]*(?:API_KEY|SECRET|PASSWORD|TOKEN)[A-Z0-9_]*[ \t]*=[ \t]*"
        # Known non-secrets: placeholders, ${VAR} references and the documented local-only
        # development database password "stocksage" (production compose requires its own).
        r"(?![^\n]*(?:change-me|changeme|example|placeholder|<|\$\{|test-only))"
        r"(?!stocksage[ \t]*$)[^ \t\n#]{8,}",
        re.MULTILINE,
    ),
}
ENV_STYLE = {".env", ".example", ".ini", ".cfg", ".sh"}
ALLOW_MARKER = "secret-scan: allow"  # for deliberate test fixtures, on the same line


def _files(root: Path) -> list[Path]:
    out: list[Path] = []
    for path in root.rglob("*"):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if not path.is_file() or path.name in SKIP_FILES:
            continue
        if path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES or path.name.startswith(".env."):
            out.append(path)
    return out


def scan(root: Path) -> list[tuple[str, int, str]]:
    findings: list[tuple[str, int, str]] = []
    for path in _files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        lines = text.splitlines()
        env_like = path.suffix in ENV_STYLE or path.name.startswith(".env")
        for rule, pattern in RULES.items():
            if rule == "env_secret_assignment" and not env_like:
                continue
            for m in pattern.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                if ALLOW_MARKER in lines[line_no - 1]:
                    continue
                findings.append((str(path.relative_to(root)), line_no, rule))
    return findings


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
    findings = scan(root)
    for file, line, rule in findings:
        print(f"{file}:{line}: possible secret ({rule})")
    print(f"secret scan: {len(findings)} finding(s) in {root.name}")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
