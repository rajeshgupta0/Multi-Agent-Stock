"""research_tasks.report_summary: executive summary written by the report module (Module 8)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "research_tasks", sa.Column("report_summary", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("research_tasks", "report_summary")
