"""phase13_1 backtest_runs progress tracking

Revision ID: 20261222_0014
Revises: 20261222_0013
Create Date: 2026-12-22 23:40:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261222_0014"
down_revision = "20261222_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("backtest_runs", sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("backtest_runs", sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("backtest_runs", "total_rows")
    op.drop_column("backtest_runs", "processed_rows")
