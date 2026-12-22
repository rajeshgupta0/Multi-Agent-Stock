"""Module 8 table names: agent_results, saved_stocks, research_reports, source_documents

agent_runs and watchlist_items are renamed (rows, constraints and indexes are kept). `reports`
was a per-format cache that can always be rebuilt from research_tasks.supervisor_output, so it
is replaced by the versioned research_reports table; older tasks get their report again on first
use.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())
SOURCE_TYPES = (
    "'market_data', 'company_profile', 'financial_statement', 'news', "
    "'official_announcement', 'regulatory_filing', 'benchmark'"
)

# (old table, new table, constraints, indexes)
RENAMES = (
    (
        "agent_runs",
        "agent_results",
        ("pk_{}", "ck_{}_status", "fk_{}_task_id_research_tasks"),
        ("ix_{}_task_id",),
    ),
    (
        "watchlist_items",
        "saved_stocks",
        (
            "pk_{}",
            "uq_{}_user_security",
            "fk_{}_user_id_users",
            "fk_{}_security_id_securities",
        ),
        ("ix_{}_security_id",),
    ),
)


def _rename(old: str, new: str, constraints: tuple[str, ...], indexes: tuple[str, ...]) -> None:
    op.rename_table(old, new)
    for c in constraints:
        op.execute(f'ALTER TABLE {new} RENAME CONSTRAINT "{c.format(old)}" TO "{c.format(new)}"')
    for i in indexes:
        op.execute(f'ALTER INDEX "{i.format(old)}" RENAME TO "{i.format(new)}"')


def upgrade() -> None:
    for old, new, constraints, indexes in RENAMES:
        _rename(old, new, constraints, indexes)
    op.drop_index("ix_reports_user_id_created_at", table_name="reports")
    op.drop_table("reports")
    op.create_table(
        "research_reports",
        sa.Column("report_id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "task_id",
            UUID,
            sa.ForeignKey("research_tasks.task_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", UUID, sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("report_json", JSONB, nullable=True),
        sa.Column("markdown", sa.Text(), nullable=True),
        sa.Column("pdf", sa.LargeBinary(), nullable=True),
        sa.Column(
            "generated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("generator_version", sa.Text(), nullable=False),
        sa.Column("llm_tokens_used", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("citation_coverage", sa.Numeric(6, 4), nullable=True),
        sa.Column("completeness", sa.Numeric(6, 4), nullable=True),
        sa.CheckConstraint("status IN ('generated', 'partial', 'failed')", name="status"),
        sa.CheckConstraint(
            "status = 'failed' OR (report_json IS NOT NULL AND markdown IS NOT NULL)",
            name="has_body",
        ),
        sa.UniqueConstraint("task_id", "version", name="uq_research_reports_task_version"),
    )
    op.create_index(
        "ix_research_reports_user_id_generated_at",
        "research_reports",
        ["user_id", sa.text("generated_at DESC")],
    )
    op.create_table(
        "source_documents",
        sa.Column("source_id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "task_id",
            UUID,
            sa.ForeignKey("research_tasks.task_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "used_in_sections",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("url_check_status", sa.Text(), nullable=True),
        sa.Column("url_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"source_type IN ({SOURCE_TYPES})", name="source_type"),
    )
    op.create_index("ix_source_documents_task_id", "source_documents", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_source_documents_task_id", table_name="source_documents")
    op.drop_table("source_documents")
    op.drop_index("ix_research_reports_user_id_generated_at", table_name="research_reports")
    op.drop_table("research_reports")
    op.create_table(
        "reports",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "task_id",
            UUID,
            sa.ForeignKey("research_tasks.task_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", UUID, sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=True),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("format IN ('html', 'pdf', 'md', 'json')", name="format"),
        sa.CheckConstraint("content IS NOT NULL OR file_path IS NOT NULL", name="has_body"),
        sa.UniqueConstraint("task_id", "format", name="uq_reports_task_format"),
    )
    op.create_index(
        "ix_reports_user_id_created_at", "reports", ["user_id", sa.text("created_at DESC")]
    )
    for old, new, constraints, indexes in RENAMES:
        _rename(new, old, constraints, indexes)
