"""reports: generated research reports cached per task and format

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "reports",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "task_id", UUID, sa.ForeignKey("research_tasks.task_id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("user_id", UUID, sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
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
    op.create_index("ix_reports_user_id_created_at", "reports", ["user_id", sa.text("created_at DESC")])


def downgrade() -> None:
    op.drop_index("ix_reports_user_id_created_at", table_name="reports")
    op.drop_table("reports")
