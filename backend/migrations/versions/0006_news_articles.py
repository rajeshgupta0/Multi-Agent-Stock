"""news_articles

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "news_articles",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("security_id", UUID, nullable=False),
        sa.Column("headline", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("content_snippet", sa.String(500), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=True),
        sa.Column("source_name", sa.Text(), nullable=True),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("published_at", TS, nullable=True),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column("relevance_score", sa.Numeric(4, 3), nullable=False),
        sa.Column("relevance_reason", sa.Text(), nullable=False),
        sa.Column("dedup_cluster_id", UUID, nullable=True),
        sa.Column("raw_provider", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_news_articles"),
        sa.ForeignKeyConstraint(
            ["security_id"],
            ["securities.security_id"],
            name="fk_news_articles_security_id_securities",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("security_id", "url", name="uq_news_articles_security_url"),
        sa.CheckConstraint(
            "source_type IN ('news', 'official_announcement', 'regulatory_filing')",
            name="ck_news_articles_source_type",
        ),
        sa.CheckConstraint(
            "relevance_score >= 0 AND relevance_score <= 1", name="ck_news_articles_relevance_score"
        ),
    )
    op.create_index(
        "ix_news_articles_security_published",
        "news_articles",
        ["security_id", sa.text("published_at DESC")],
    )
    op.create_index("ix_news_articles_dedup_cluster_id", "news_articles", ["dedup_cluster_id"])


def downgrade() -> None:
    op.drop_index("ix_news_articles_dedup_cluster_id", table_name="news_articles")
    op.drop_index("ix_news_articles_security_published", table_name="news_articles")
    op.drop_table("news_articles")
