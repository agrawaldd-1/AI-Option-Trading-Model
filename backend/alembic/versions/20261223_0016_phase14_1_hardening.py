"""phase14_1 hardening columns

Revision ID: 20261223_0016
Revises: 20261222_0015
Create Date: 2026-12-23 00:30:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261223_0016"
down_revision = "20261222_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("broker_token_sessions", sa.Column("encrypted_token", sa.Text(), nullable=True))
    op.add_column("broker_token_sessions", sa.Column("state_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("broker_token_sessions", sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("broker_token_sessions", sa.Column("last_error", sa.Text(), nullable=True))

    op.add_column(
        "live_ingestion_jobs",
        sa.Column("queue_overflow_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("live_ingestion_jobs", sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column(
        "data_gap_records",
        sa.Column("status", sa.String(length=24), nullable=False, server_default="DETECTED"),
    )


def downgrade() -> None:
    op.drop_column("data_gap_records", "status")
    op.drop_column("live_ingestion_jobs", "last_heartbeat_at")
    op.drop_column("live_ingestion_jobs", "queue_overflow_count")
    op.drop_column("broker_token_sessions", "last_error")
    op.drop_column("broker_token_sessions", "last_verified_at")
    op.drop_column("broker_token_sessions", "state_expires_at")
    op.drop_column("broker_token_sessions", "encrypted_token")
