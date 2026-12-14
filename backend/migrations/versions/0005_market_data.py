"""market data: price_bars, data_fetch_log, company_profiles, financial_statements

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)
PRICE = sa.Numeric(18, 6)


def _security_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["security_id"],
        ["securities.security_id"],
        name=f"fk_{table}_security_id_securities",
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "price_bars",
        sa.Column("security_id", UUID, nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("interval", sa.Text(), server_default=sa.text("'1d'"), nullable=False),
        sa.Column("price_basis", sa.Text(), nullable=False),
        sa.Column("open", PRICE, nullable=True),
        sa.Column("high", PRICE, nullable=True),
        sa.Column("low", PRICE, nullable=True),
        sa.Column("close", PRICE, nullable=True),
        sa.Column("adj_close", PRICE, nullable=True),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.Column(
            "validation_flags",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "security_id", "interval", "trade_date", "price_basis", name="pk_price_bars"
        ),
        _security_fk("price_bars"),
        sa.CheckConstraint("price_basis IN ('raw', 'adjusted')", name="ck_price_bars_price_basis"),
        sa.CheckConstraint("interval IN ('1d', '1wk', '1mo')", name="ck_price_bars_interval"),
    )

    op.create_table(
        "data_fetch_log",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("security_id", UUID, nullable=True),
        sa.Column("dataset", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "request_params",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.Column("row_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("validation", postgresql.JSONB(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_data_fetch_log"),
        _security_fk("data_fetch_log"),
        sa.CheckConstraint(
            "dataset IN ('prices', 'profile', 'income', 'balance', 'cashflow', 'news')",
            name="ck_data_fetch_log_dataset",
        ),
        sa.CheckConstraint(
            "status IN ('success', 'no_data', 'error')", name="ck_data_fetch_log_status"
        ),
    )
    op.create_index(
        "ix_data_fetch_log_security_dataset_retrieved",
        "data_fetch_log",
        ["security_id", "dataset", sa.text("retrieved_at DESC")],
    )

    op.create_table(
        "company_profiles",
        sa.Column("security_id", UUID, nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sector", sa.Text(), nullable=True),
        sa.Column("industry", sa.Text(), nullable=True),
        sa.Column("exchange", sa.Text(), nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("website", sa.Text(), nullable=True),
        sa.Column("employees", sa.Integer(), nullable=True),
        sa.Column("market_cap", sa.Numeric(), nullable=True),
        sa.Column("shares_outstanding", sa.Numeric(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("security_id", name="pk_company_profiles"),
        _security_fk("company_profiles"),
    )

    op.create_table(
        "financial_statements",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("security_id", UUID, nullable=False),
        sa.Column("statement_type", sa.Text(), nullable=False),
        sa.Column("period_type", sa.Text(), nullable=False),
        sa.Column("fiscal_period_end", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("reported_currency", sa.String(3), nullable=True),
        sa.Column("line_items", postgresql.JSONB(), nullable=False),
        sa.Column(
            "unavailable_items",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "derived_items",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "validation_flags",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("unit", sa.Text(), server_default=sa.text("'absolute'"), nullable=False),
        sa.Column("scale", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_financial_statements"),
        _security_fk("financial_statements"),
        sa.UniqueConstraint(
            "security_id",
            "statement_type",
            "period_type",
            "fiscal_period_end",
            name="uq_financial_statements_period",
        ),
        sa.CheckConstraint(
            "statement_type IN ('income', 'balance', 'cashflow')",
            name="ck_financial_statements_statement_type",
        ),
        sa.CheckConstraint(
            "period_type IN ('annual', 'quarterly')", name="ck_financial_statements_period_type"
        ),
    )


def downgrade() -> None:
    op.drop_table("financial_statements")
    op.drop_table("company_profiles")
    op.drop_index("ix_data_fetch_log_security_dataset_retrieved", table_name="data_fetch_log")
    op.drop_table("data_fetch_log")
    op.drop_table("price_bars")
