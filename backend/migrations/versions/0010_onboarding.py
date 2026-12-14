"""user_preferences.onboarded_at: first-login onboarding completed

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_preferences", sa.Column("onboarded_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Users who already saved preferences have effectively been onboarded.
    op.execute("UPDATE user_preferences SET onboarded_at = updated_at")


def downgrade() -> None:
    op.drop_column("user_preferences", "onboarded_at")
