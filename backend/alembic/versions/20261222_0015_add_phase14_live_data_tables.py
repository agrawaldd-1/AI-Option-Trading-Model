"""add phase14 live data tables

Revision ID: 20261222_0015
Revises: 20261222_0014
Create Date: 2026-12-22 23:58:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261222_0015"
down_revision = "20261222_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "broker_token_sessions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("state_nonce", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=True),
        sa.Column("access_token_masked", sa.String(length=32), nullable=True),
        sa.Column("plan_tier", sa.String(length=24), nullable=False),
        sa.Column("permissions_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_broker_token_sessions_state_nonce", "broker_token_sessions", ["state_nonce"])
    op.create_table(
        "live_ingestion_jobs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("job_uid", sa.String(length=64), nullable=False),
        sa.Column("job_type", sa.String(length=48), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("symbols_count", sa.Integer(), nullable=False),
        sa.Column("events_received", sa.Integer(), nullable=False),
        sa.Column("candles_persisted", sa.Integer(), nullable=False),
        sa.Column("quotes_persisted", sa.Integer(), nullable=False),
        sa.Column("gaps_detected", sa.Integer(), nullable=False),
        sa.Column("error_details", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_uid"),
    )
    op.create_table(
        "live_feed_health",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("feed_status", sa.String(length=32), nullable=False),
        sa.Column("ws_connected", sa.Boolean(), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delay_seconds", sa.Float(), nullable=True),
        sa.Column("reconnect_count", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "websocket_session_records",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("session_uid", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("subscribed_symbols_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("messages_received", sa.Integer(), nullable=False),
        sa.Column("duplicates_dropped", sa.Integer(), nullable=False),
        sa.Column("out_of_order_dropped", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_uid"),
    )
    op.create_table(
        "data_gap_records",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_symbol", sa.String(length=64), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("gap_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gap_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recovered", sa.Boolean(), nullable=False),
        sa.Column("recovery_source", sa.String(length=48), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_data_gap_records_instrument_symbol", "data_gap_records", ["instrument_symbol"])
    op.create_table(
        "expired_options_checkpoints",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("checkpoint_uid", sa.String(length=64), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("daily_requests_used", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("checkpoint_uid"),
    )
    op.create_table(
        "holdout_collection_reports",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("session_date_ist", sa.Date(), nullable=False),
        sa.Column("calendar_valid", sa.Boolean(), nullable=False),
        sa.Column("expected_5m_bars", sa.Integer(), nullable=False),
        sa.Column("observed_5m_bars", sa.Integer(), nullable=False),
        sa.Column("feature_coverage_pct", sa.Float(), nullable=False),
        sa.Column("options_quote_count", sa.Integer(), nullable=False),
        sa.Column("session_complete", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_date_ist"),
    )


def downgrade() -> None:
    op.drop_table("holdout_collection_reports")
    op.drop_table("expired_options_checkpoints")
    op.drop_index("ix_data_gap_records_instrument_symbol", table_name="data_gap_records")
    op.drop_table("data_gap_records")
    op.drop_table("websocket_session_records")
    op.drop_table("live_feed_health")
    op.drop_table("live_ingestion_jobs")
    op.drop_index("ix_broker_token_sessions_state_nonce", table_name="broker_token_sessions")
    op.drop_table("broker_token_sessions")
