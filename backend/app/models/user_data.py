"""User-owned tables. Every query on these must filter by the authenticated user_id."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.markets import (
    AGENT_NAMES,
    ANALYSIS_PERIODS,
    EXCHANGES,
    PRICE_INTERVALS,
    RESEARCH_STATUSES,
    THEMES,
    sql_in_list,
)
from app.db.base import Base
from app.models.security import Security


class SavedStock(Base):
    __tablename__ = "saved_stocks"
    __table_args__ = (
        UniqueConstraint("user_id", "security_id", name="uq_saved_stocks_user_security"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )
    security_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("securities.security_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    security: Mapped[Security] = relationship(lazy="raise")


class UserPreferences(Base):
    __tablename__ = "user_preferences"
    __table_args__ = (
        CheckConstraint(
            f"preferred_markets <@ ARRAY[{sql_in_list(EXCHANGES)}]::text[] "
            "AND cardinality(preferred_markets) > 0",
            name="preferred_markets",
        ),
        CheckConstraint(
            f"default_exchange IS NULL OR default_exchange IN ({sql_in_list(EXCHANGES)})",
            name="default_exchange",
        ),
        CheckConstraint(
            f"analysis_period IN ({sql_in_list(ANALYSIS_PERIODS)})", name="analysis_period"
        ),
        CheckConstraint(
            f"price_interval IN ({sql_in_list(PRICE_INTERVALS)})", name="price_interval"
        ),
        CheckConstraint(f"theme IS NULL OR theme IN ({sql_in_list(THEMES)})", name="theme"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True
    )
    preferred_markets: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("ARRAY['NSE','BSE']::text[]")
    )
    default_exchange: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis_period: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'1Y'"))
    price_interval: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'1d'"))
    theme: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResearchTask(Base):
    __tablename__ = "research_tasks"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in_list(RESEARCH_STATUSES)})", name="status"),
        CheckConstraint(
            f"analysis_period IN ({sql_in_list(ANALYSIS_PERIODS)})", name="analysis_period"
        ),
        CheckConstraint(
            f"requested_agents <@ ARRAY[{sql_in_list(AGENT_NAMES)}]::text[]",
            name="requested_agents",
        ),
        Index("ix_research_tasks_user_id_created_at", "user_id", text("created_at DESC")),
        Index(
            "ix_research_tasks_user_security_created",
            "user_id",
            "security_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_research_tasks_active",
            "user_id",
            "security_id",
            "analysis_period",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )
    security_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("securities.security_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    analysis_period: Mapped[str] = mapped_column(Text, nullable=False)
    requested_agents: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Per-stage / per-agent status and timings, streamed to the client.
    progress: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # Validated agent outputs keyed by agent name.
    agent_outputs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # ConsolidatedResearch (app/supervisor/consolidate.py): the only input of the report module.
    supervisor_output: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # ReportSummary (app/reports/summary.py), written on first use by the report module.
    report_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # References to the stored rows the run used (price range, statement ids, article ids).
    data_snapshot_ids: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    llm_tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    rerun_of: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("research_tasks.task_id", ondelete="SET NULL"),
        nullable=True,
    )

    security: Mapped[Security] = relationship(lazy="raise")


AGENT_RUN_STATUSES: tuple[str, ...] = ("completed", "partial", "failed", "timeout", "skipped")


class AgentResult(Base):
    """Audit row per agent execution inside a research task."""

    __tablename__ = "agent_results"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in_list(AGENT_RUN_STATUSES)})", name="status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("research_tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_name: Mapped[str] = mapped_column(Text, nullable=False)
    agent_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


REPORT_STATUSES: tuple[str, ...] = ("generated", "partial", "failed")
SOURCE_TYPES: tuple[str, ...] = (
    "market_data",
    "company_profile",
    "financial_statement",
    "news",
    "official_announcement",
    "regulatory_filing",
    "benchmark",
)


class ResearchReport(Base):
    """One generated version of a task's report, with its Markdown and PDF."""

    __tablename__ = "research_reports"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in_list(REPORT_STATUSES)})", name="status"),
        CheckConstraint(
            "status = 'failed' OR (report_json IS NOT NULL AND markdown IS NOT NULL)",
            name="has_body",
        ),
        UniqueConstraint("task_id", "version", name="uq_research_reports_task_version"),
        Index("ix_research_reports_user_id_generated_at", "user_id", text("generated_at DESC")),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("research_tasks.task_id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    markdown: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    generator_version: Mapped[str] = mapped_column(Text, nullable=False)
    llm_tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    citation_coverage: Mapped[float | None] = mapped_column(
        Numeric(6, 4, asdecimal=False), nullable=True
    )
    completeness: Mapped[float | None] = mapped_column(
        Numeric(6, 4, asdecimal=False), nullable=True
    )

    task: Mapped[ResearchTask] = relationship(lazy="raise")


class SourceDocument(Base):
    """A source used by a task's report, once per URL and retrieval time."""

    __tablename__ = "source_documents"
    __table_args__ = (
        CheckConstraint(f"source_type IN ({sql_in_list(SOURCE_TYPES)})", name="source_type"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("research_tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    source_name: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_in_sections: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    url_check_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    url_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
