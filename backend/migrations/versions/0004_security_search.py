"""security search: pg_trgm extension and trigram indexes

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_index(
        "ix_securities_name_trgm",
        "securities",
        ["name"],
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_securities_symbol_trgm",
        "securities",
        ["symbol"],
        postgresql_using="gin",
        postgresql_ops={"symbol": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_securities_symbol_trgm", table_name="securities")
    op.drop_index("ix_securities_name_trgm", table_name="securities")
    # pg_trgm is left installed: other objects may depend on it.
