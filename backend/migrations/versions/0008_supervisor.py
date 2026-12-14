"""research task orchestration: progress, outputs, audit table agent_runs

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())
UUID = postgresql.UUID(as_uuid=True)

TASK_COLUMNS = (
    sa.Column("progress", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    sa.Column("agent_outputs", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    sa.Column("supervisor_output", JSONB, nullable=True),
    sa.Column("data_snapshot_ids", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    sa.Column("llm_tokens_used", sa.Integer(), nullable=False, server_default=sa.text("0")),
    sa.Column("rerun_of", UUID, nullable=True),
)


def upgrade() -> None:
    for column in TASK_COLUMNS:
        op.add_column("research_tasks", column)
    op.create_foreign_key(
        "fk_research_tasks_rerun_of_research_tasks",
        "research_tasks",
        "research_tasks",
        ["rerun_of"],
        ["task_id"],
        ondelete="SET NULL",
    )
    # Idempotency: at most one active task per user, security and period.
    op.create_index(
        "ix_research_tasks_active",
        "research_tasks",
        ["user_id", "security_id", "analysis_period"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_table(
        "agent_runs",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "task_id",
            UUID,
            sa.ForeignKey("research_tasks.task_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("agent_name", sa.Text(), nullable=False),
        sa.Column("agent_version", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("output", JSONB, nullable=True),
        sa.CheckConstraint(
            "status IN ('completed', 'partial', 'failed', 'timeout', 'skipped')",
            name="status",
        ),
    )
    op.create_index("ix_agent_runs_task_id", "agent_runs", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_runs_task_id", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_index("ix_research_tasks_active", table_name="research_tasks")
    op.drop_constraint(
        "fk_research_tasks_rerun_of_research_tasks", "research_tasks", type_="foreignkey"
    )
    for column in reversed(TASK_COLUMNS):
        op.drop_column("research_tasks", column.name)
