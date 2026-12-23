from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_missing_jwt_secret_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        _settings()


def test_short_jwt_secret_fails_fast() -> None:
    with pytest.raises(ValidationError, match="at least 32"):
        _settings(JWT_SECRET="too-short")


def test_defaults() -> None:
    s = _settings(JWT_SECRET="x" * 32)
    assert s.ACCESS_TOKEN_MINUTES == 15
    assert s.REFRESH_TOKEN_DAYS == 7
    assert s.JWT_ALG == "HS256"


@pytest.mark.parametrize(
    ("given", "used"),
    [
        (
            "postgresql://u:p@h.example/db?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://u:p@h.example/db?ssl=require",
        ),
        ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ],
)
def test_database_url_as_hosts_show_it(given: str, used: str) -> None:
    assert used == _settings(JWT_SECRET="x" * 32, DATABASE_URL=given).DATABASE_URL


@pytest.mark.parametrize("origin", ["*", "https://*.vercel.app", "https://a.test/path", "a.test"])
def test_wildcard_and_loose_origins_are_refused(origin: str) -> None:
    with pytest.raises(ValidationError, match="explicit origin"):
        _settings(JWT_SECRET="x" * 32, FRONTEND_ORIGIN=origin)


def test_multiple_cors_origins() -> None:
    s = _settings(JWT_SECRET="x" * 32, FRONTEND_ORIGIN="http://a.test, http://b.test")
    assert s.cors_origins == ["http://a.test", "http://b.test"]
