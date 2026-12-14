"""Index for per-security task lookups (compare / workspace / filtered history)

EXPLAIN on 50k tasks showed these queries combining two single-purpose indexes with a
BitmapAnd; one composite index serves them directly. See docs/security.md (database).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_research_tasks_user_security_created",
        "research_tasks",
        ["user_id", "security_id", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("ix_research_tasks_user_security_created", table_name="research_tasks")
