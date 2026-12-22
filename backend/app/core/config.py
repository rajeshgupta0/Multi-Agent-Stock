"""Application settings, loaded from environment variables (and `.env` files).

The app refuses to start if a required secret is missing or too weak.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Repo-root .env first, then backend/.env (later files win).
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # --- App -----------------------------------------------------------------
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True

    # --- Database ------------------------------------------------------------
    DATABASE_URL: str = "postgresql+asyncpg://stocksage:stocksage@localhost:5432/stocksage"
    REDIS_URL: str | None = None
    # Per process. Production: workers x (pool + overflow) must stay below Postgres
    # max_connections (default 100), e.g. 4 gunicorn workers x (10 + 5) = 60.
    DB_POOL_SIZE: int = Field(default=10, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=5, ge=0, le=100)
    DB_POOL_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0)
    DB_POOL_RECYCLE_SECONDS: int = Field(default=1800, ge=60)
    DB_STATEMENT_TIMEOUT_MS: int = Field(default=30000, ge=1000)

    # --- Auth ----------------------------------------------------------------
    JWT_SECRET: SecretStr
    JWT_ALG: Literal["HS256", "HS384", "HS512"] = "HS256"
    ACCESS_TOKEN_MINUTES: int = Field(default=15, gt=0)
    REFRESH_TOKEN_DAYS: int = Field(default=7, gt=0)
    # Secure cookies need HTTPS; set false only for plain-http local development.
    COOKIE_SECURE: bool = True
    # "lax" when the web app and the API share a site; "none" when they are on different sites
    # (e.g. vercel.app and onrender.com). "none" needs COOKIE_SECURE.
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    AUTH_RATE_LIMIT_PER_MINUTE: int = Field(default=5, gt=0)
    AUTH_RATE_LIMIT_PER_IP_PER_MINUTE: int = Field(default=30, gt=0)

    # --- HTTP ----------------------------------------------------------------
    FRONTEND_ORIGIN: str = "http://localhost:5173"
    # Send Strict-Transport-Security (only when the site is served over HTTPS).
    HSTS_ENABLED: bool = False
    # Emails allowed to read /api/v1/health/details (comma-separated). Empty = nobody.
    ADMIN_EMAILS: str = ""

    # --- Rate limits (per user unless noted) -----------------------------------
    SEARCH_RATE_LIMIT_PER_MINUTE: int = Field(default=30, gt=0)
    RESEARCH_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)
    REPORT_RATE_LIMIT_PER_MINUTE: int = Field(default=30, gt=0)
    AGENT_RUN_RATE_LIMIT_PER_MINUTE: int = Field(default=20, gt=0)
    PRICE_RATE_LIMIT_PER_MINUTE: int = Field(default=120, gt=0)

    # --- LLM -----------------------------------------------------------------
    LLM_PROVIDER: str = "anthropic"
    LLM_MODEL: str = "claude-opus-5-5"
    LLM_API_KEY: SecretStr | None = None
    LLM_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0)
    # Hard cap on LLM tokens (input + output) for one research task or agent run; once
    # reached, further LLM calls are refused and agents fall back to template text.
    LLM_MAX_TOKENS_PER_TASK: int = Field(default=150_000, gt=0)
    # Optional prices (USD per million tokens) for cost logging; unset = tokens only.
    LLM_INPUT_PRICE_PER_MTOK: float | None = Field(default=None, ge=0)
    LLM_OUTPUT_PRICE_PER_MTOK: float | None = Field(default=None, ge=0)

    # --- Data providers -------------------------------------------------------
    FMP_API_KEY: SecretStr | None = None
    FINNHUB_API_KEY: SecretStr | None = None
    NEWSAPI_KEY: SecretStr | None = None
    ALPHAVANTAGE_API_KEY: SecretStr | None = None
    SEC_USER_AGENT: str | None = None
    CACHE_TTL_SECONDS: int = Field(default=900, ge=0)

    # --- News ---------------------------------------------------------------
    NEWS_TTL_SECONDS: int = Field(default=1800, ge=0)  # stored news reused for this long
    NEWS_GDELT_ENABLED: bool = True
    NEWS_YFINANCE_FALLBACK: bool = True
    # Published exchange announcement feeds (RSS/Atom). Unset = not retrieved (data gap).
    NSE_ANNOUNCEMENTS_RSS_URL: str | None = None
    BSE_ANNOUNCEMENTS_RSS_URL: str | None = None
    # Investor-relations feeds, JSON: {"NSE:INFY": "https://.../rss.xml"}
    NEWS_IR_RSS_FEEDS: dict[str, str] = Field(default_factory=dict)

    # --- News sentiment -----------------------------------------------------
    # llm | finbert | both. Unset: "llm" in production (FinBERT needs about 1 GB of memory),
    # "both" elsewhere.
    SENTIMENT_ENGINE: Literal["llm", "finbert", "both"] | None = None
    # FinBERT needs the optional "ml" extra (transformers + torch); otherwise it is skipped.
    FINBERT_ENABLED: bool = True
    FINBERT_MODEL: str = "ProsusAI/finbert"

    # --- Reports ------------------------------------------------------------
    # Static charts need kaleido + a headless Chrome/Chromium; disable to skip them.
    REPORT_CHARTS_ENABLED: bool = True
    REPORT_BUILD_TIMEOUT_SECONDS: float = Field(default=120.0, gt=0)

    # --- Supervisor (Module 7) -----------------------------------------------
    SUPERVISOR_MAX_RETRIES: int = Field(default=2, ge=0, le=5)  # retries after the first attempt
    AGENT_TIMEOUT_SECONDS: float = Field(default=120.0, gt=0)  # per agent attempt
    # Wait before retry 1, 2, ... (the last value repeats). Comma-separated seconds.
    SUPERVISOR_BACKOFF_SECONDS: str = "1,3"
    # LangGraph checkpoints of a running task. "postgres" needs: pip install -e ".[checkpoint]"
    SUPERVISOR_CHECKPOINTER: Literal["memory", "postgres", "none"] = "memory"

    @field_validator("JWT_SECRET")
    @classmethod
    def _jwt_secret_strong_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(f"JWT_SECRET must be at least {MIN_JWT_SECRET_LENGTH} characters long")
        return value

    @field_validator("DATABASE_URL")
    @classmethod
    def _asyncpg_url(cls, value: str) -> str:
        """Accept the URL as hosts show it (postgres://...?sslmode=require&channel_binding=...)
        and turn it into the asyncpg form."""
        value = re.sub(r"^postgres(ql)?://", "postgresql+asyncpg://", value.strip())
        base, _, query = value.partition("?")
        params = []
        for part in filter(None, query.split("&")):
            key, _, val = part.partition("=")
            if key == "sslmode":
                params.append(f"ssl={val}")
            elif key != "channel_binding":  # libpq only; asyncpg negotiates it itself
                params.append(part)
        return base + ("?" + "&".join(params) if params else "")

    @field_validator("FRONTEND_ORIGIN")
    @classmethod
    def _strict_origins(cls, value: str) -> str:
        # Credentials (the refresh cookie) are allowed cross-origin, so origins must be
        # explicit scheme://host[:port] values: no wildcard, no paths.
        for origin in (o.strip() for o in value.split(",")):
            if not origin:
                continue
            if "*" in origin or not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", origin):
                raise ValueError(f"FRONTEND_ORIGIN entry {origin!r} must be an explicit origin")
        return value

    @model_validator(mode="after")
    def _cross_site_cookie_needs_https(self) -> Settings:
        if self.COOKIE_SAMESITE == "none" and not self.COOKIE_SECURE:
            raise ValueError("COOKIE_SAMESITE=none needs COOKIE_SECURE=true (browsers require it)")
        return self

    @property
    def sentiment_engine(self) -> Literal["llm", "finbert", "both"]:
        return self.SENTIMENT_ENGINE or ("llm" if self.ENVIRONMENT == "production" else "both")

    @property
    def cors_origins(self) -> list[str]:
        """FRONTEND_ORIGIN may hold several comma-separated origins."""
        return [o.strip() for o in self.FRONTEND_ORIGIN.split(",") if o.strip()]

    @property
    def admin_emails(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.ADMIN_EMAILS.split(",") if e.strip())


@lru_cache
def get_settings() -> Settings:
    # JWT_SECRET has no default, so a missing value raises a ValidationError here.
    return Settings()
