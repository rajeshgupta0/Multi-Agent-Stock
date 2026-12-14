"""Stored market data (shared, not user-owned): price bars, profiles, statements, fetch log."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

PRICE = Numeric(18, 6)
DATASETS = ("prices", "profile", "income", "balance", "cashflow", "news")
FETCH_STATUSES = ("success", "no_data", "error")


class PriceBar(Base):
    __tablename__ = "price_bars"
    __table_args__ = (
        PrimaryKeyConstraint(
            "security_id", "interval", "trade_date", "price_basis", name="pk_price_bars"
        ),
        CheckConstraint("price_basis IN ('raw', 'adjusted')", name="price_basis"),
        CheckConstraint("interval IN ('1d', '1wk', '1mo')", name="interval"),
    )

    security_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("securities.security_id", ondelete="CASCADE")
    )
    trade_date: Mapped[date] = mapped_column(Date)
    interval: Mapped[str] = mapped_column(Text, server_default=text("'1d'"))
    price_basis: Mapped[str] = mapped_column(Text)
    open: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    high: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    low: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    close: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    adj_close: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    validation_flags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )


class DataFetchLog(Base):
    __tablename__ = "data_fetch_log"
    __table_args__ = (
        CheckConstraint(
            "dataset IN ('prices', 'profile', 'income', 'balance', 'cashflow', 'news')",
            name="dataset",
        ),
        CheckConstraint("status IN ('success', 'no_data', 'error')", name="status"),
        Index(
            "ix_data_fetch_log_security_dataset_retrieved",
            "security_id",
            "dataset",
            text("retrieved_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    security_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("securities.security_id", ondelete="CASCADE"), nullable=True
    )
    dataset: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    # Validation report produced at ingest time (prices), for audit.
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class CompanyProfileRow(Base):
    __tablename__ = "company_profiles"

    security_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("securities.security_id", ondelete="CASCADE"),
        primary_key=True,
    )
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sector: Mapped[str | None] = mapped_column(Text, nullable=True)
    industry: Mapped[str | None] = mapped_column(Text, nullable=True)
    exchange: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    employees: Mapped[int | None] = mapped_column(Integer, nullable=True)
    market_cap: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    shares_outstanding: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FinancialStatementRow(Base):
    __tablename__ = "financial_statements"
    __table_args__ = (
        UniqueConstraint(
            "security_id",
            "statement_type",
            "period_type",
            "fiscal_period_end",
            name="uq_financial_statements_period",
        ),
        CheckConstraint(
            "statement_type IN ('income', 'balance', 'cashflow')", name="statement_type"
        ),
        CheckConstraint("period_type IN ('annual', 'quarterly')", name="period_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    security_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("securities.security_id", ondelete="CASCADE"), nullable=False
    )
    statement_type: Mapped[str] = mapped_column(Text, nullable=False)
    period_type: Mapped[str] = mapped_column(Text, nullable=False)
    fiscal_period_end: Mapped[date] = mapped_column(Date, nullable=False)
    # Trading currency of the listing; values are in reported_currency.
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reported_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    line_items: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    unavailable_items: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    derived_items: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    validation_flags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    unit: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'absolute'"))
    scale: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


NEWS_SOURCE_TYPES = ("news", "official_announcement", "regulatory_filing")
SNIPPET_MAX_CHARS = 500


class NewsArticle(Base):
    """A news item or official announcement linked to one security.

    Only headline, a short description and a snippet (<= 500 chars) are stored, never the full
    article text. `url` is the normalised URL (tracking parameters removed), unique per security.
    """

    __tablename__ = "news_articles"
    __table_args__ = (
        UniqueConstraint("security_id", "url", name="uq_news_articles_security_url"),
        CheckConstraint(
            "source_type IN ('news', 'official_announcement', 'regulatory_filing')",
            name="source_type",
        ),
        CheckConstraint("relevance_score >= 0 AND relevance_score <= 1", name="relevance_score"),
        CheckConstraint(
            "sentiment_label IS NULL OR sentiment_label IN ('positive', 'negative', 'neutral')",
            name="sentiment_label",
        ),
        Index("ix_news_articles_security_published", "security_id", text("published_at DESC")),
        Index("ix_news_articles_dedup_cluster_id", "dedup_cluster_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    security_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("securities.security_id", ondelete="CASCADE"), nullable=False
    )
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_snippet: Mapped[str | None] = mapped_column(String(SNIPPET_MAX_CHARS), nullable=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    # When the item was published (as reported); separate from when we retrieved it.
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    language: Mapped[str | None] = mapped_column(Text, nullable=True)
    relevance_score: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    relevance_reason: Mapped[str] = mapped_column(Text, nullable=False)
    dedup_cluster_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    raw_provider: Mapped[str] = mapped_column(Text, nullable=False)  # which API/feed served it

    # --- sentiment (News & Sentiment agent); NULL until the article has been analysed
    sentiment_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    sentiment_confidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    sentiment_method: Mapped[str | None] = mapped_column(Text, nullable=True)
    sentiment_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    finbert_scores: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    llm_sentiment_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_types: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    sentiment_analysis: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    sentiment_engine: Mapped[str | None] = mapped_column(Text, nullable=True)
    sentiment_scored_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
