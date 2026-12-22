"""Aktiensplits, einmalige Hinweise"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "3c1f7a90be42"
down_revision = "185205aa4c2f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "price_anchors",
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("closes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("symbol"),
    )
    op.create_table(
        "stock_splits",
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("factor", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol", "effective_at"),
    )
    op.add_column("notifications", sa.Column("url", sa.Text(), nullable=True))
    op.add_column("notifications", sa.Column("ref", sa.String(length=120), nullable=True))
    op.create_unique_constraint("uq_notifications_ref", "notifications", ["user_id", "ref"])


def downgrade() -> None:
    op.drop_constraint("uq_notifications_ref", "notifications", type_="unique")
    op.drop_column("notifications", "ref")
    op.drop_column("notifications", "url")
    op.drop_table("stock_splits")
    op.drop_table("price_anchors")
