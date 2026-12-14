"""user data: securities, watchlist_items, user_preferences, research_tasks

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXCHANGES = "'NSE', 'BSE', 'NYSE', 'NASDAQ'"
PERIODS = "'1M', '3M', '6M', '1Y', '3Y', '5Y'"
INTERVALS = "'1d', '1wk', '1mo'"
THEMES = "'light', 'dark', 'system'"
STATUSES = "'queued', 'running', 'completed', 'partial', 'failed'"
AGENTS = "'fundamental', 'technical', 'news', 'risk'"

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def _uuid_pk(name: str) -> sa.Column[object]:
    return sa.Column(name, UUID, server_default=sa.text("gen_random_uuid()"), nullable=False)


def _now(name: str) -> sa.Column[object]:
    return sa.Column(name, TS, server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "securities",
        _uuid_pk("security_id"),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("exchange", sa.Text(), nullable=False),
        sa.Column("provider_symbol", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("sector", sa.Text(), nullable=True),
        sa.Column("industry", sa.Text(), nullable=True),
        sa.Column("isin", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("retrieved_at", TS, nullable=False),
        _now("created_at"),
        _now("updated_at"),
        sa.PrimaryKeyConstraint("security_id", name="pk_securities"),
        sa.UniqueConstraint("symbol", "exchange", name="uq_securities_symbol_exchange"),
        sa.CheckConstraint(f"exchange IN ({EXCHANGES})", name="ck_securities_exchange"),
    )

    op.create_table(
        "watchlist_items",
        _uuid_pk("id"),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("security_id", UUID, nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        _now("added_at"),
        sa.PrimaryKeyConstraint("id", name="pk_watchlist_items"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_watchlist_items_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["security_id"],
            ["securities.security_id"],
            name="fk_watchlist_items_security_id_securities",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("user_id", "security_id", name="uq_watchlist_items_user_security"),
    )
    op.create_index("ix_watchlist_items_security_id", "watchlist_items", ["security_id"])

    op.create_table(
        "user_preferences",
        sa.Column("user_id", UUID, nullable=False),
        sa.Column(
            "preferred_markets",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("ARRAY['NSE','BSE']::text[]"),
            nullable=False,
        ),
        sa.Column("default_exchange", sa.Text(), nullable=True),
        sa.Column("analysis_period", sa.Text(), server_default=sa.text("'1Y'"), nullable=False),
        sa.Column("price_interval", sa.Text(), server_default=sa.text("'1d'"), nullable=False),
        sa.Column("theme", sa.Text(), nullable=True),
        _now("updated_at"),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_preferences"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_user_preferences_user_id_users",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            f"preferred_markets <@ ARRAY[{EXCHANGES}]::text[] "
            "AND cardinality(preferred_markets) > 0",
            name="ck_user_preferences_preferred_markets",
        ),
        sa.CheckConstraint(
            f"default_exchange IS NULL OR default_exchange IN ({EXCHANGES})",
            name="ck_user_preferences_default_exchange",
        ),
        sa.CheckConstraint(
            f"analysis_period IN ({PERIODS})", name="ck_user_preferences_analysis_period"
        ),
        sa.CheckConstraint(
            f"price_interval IN ({INTERVALS})", name="ck_user_preferences_price_interval"
        ),
        sa.CheckConstraint(
            f"theme IS NULL OR theme IN ({THEMES})", name="ck_user_preferences_theme"
        ),
    )

    op.create_table(
        "research_tasks",
        _uuid_pk("task_id"),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("security_id", UUID, nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("analysis_period", sa.Text(), nullable=False),
        sa.Column("requested_agents", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("started_at", TS, nullable=True),
        sa.Column("completed_at", TS, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        _now("created_at"),
        sa.PrimaryKeyConstraint("task_id", name="pk_research_tasks"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_research_tasks_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["security_id"],
            ["securities.security_id"],
            name="fk_research_tasks_security_id_securities",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="ck_research_tasks_status"),
        sa.CheckConstraint(
            f"analysis_period IN ({PERIODS})", name="ck_research_tasks_analysis_period"
        ),
        sa.CheckConstraint(
            f"requested_agents <@ ARRAY[{AGENTS}]::text[]",
            name="ck_research_tasks_requested_agents",
        ),
    )
    op.create_index(
        "ix_research_tasks_user_id_created_at",
        "research_tasks",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index("ix_research_tasks_security_id", "research_tasks", ["security_id"])


def downgrade() -> None:
    op.drop_index("ix_research_tasks_security_id", table_name="research_tasks")
    op.drop_index("ix_research_tasks_user_id_created_at", table_name="research_tasks")
    op.drop_table("research_tasks")
    op.drop_table("user_preferences")
    op.drop_index("ix_watchlist_items_security_id", table_name="watchlist_items")
    op.drop_table("watchlist_items")
    op.drop_table("securities")
