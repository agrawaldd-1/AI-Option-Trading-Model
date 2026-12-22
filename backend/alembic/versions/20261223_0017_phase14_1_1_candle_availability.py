"""phase14_1_1 candle availability provenance

Revision ID: 20261223_0017
Revises: 20261223_0016
Create Date: 2026-12-23 00:55:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261223_0017"
down_revision = "20261223_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("market_candles", sa.Column("available_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("market_candles", "available_at")
