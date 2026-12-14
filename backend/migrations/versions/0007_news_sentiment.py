"""news_articles sentiment columns

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())

COLUMNS = (
    ("sentiment_label", sa.Text()),
    ("sentiment_confidence", sa.Text()),
    ("sentiment_method", sa.Text()),
    ("sentiment_rationale", sa.Text()),
    ("finbert_scores", JSONB),
    ("llm_sentiment_label", sa.Text()),
    ("summary", sa.Text()),
    ("event_types", JSONB),
    ("sentiment_analysis", JSONB),
    ("sentiment_engine", sa.Text()),
    ("sentiment_scored_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column("news_articles", sa.Column(name, type_, nullable=True))
    op.create_check_constraint(
        "sentiment_label",
        "news_articles",
        "sentiment_label IS NULL OR sentiment_label IN ('positive', 'negative', 'neutral')",
    )


def downgrade() -> None:
    # op.f(): the name is already final; without it the naming convention re-prefixes it.
    op.drop_constraint(op.f("ck_news_articles_sentiment_label"), "news_articles", type_="check")
    for name, _type in reversed(COLUMNS):
        op.drop_column("news_articles", name)
