"""add phase12 risk tables

Revision ID: 20261222_0011
Revises: 20261222_0010
Create Date: 2026-12-22 12:50:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261222_0011"
down_revision = "20261222_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "risk_config_versions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("config_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("simulated_research_only", sa.Boolean(), nullable=False),
        sa.Column("live_trading_enabled", sa.Boolean(), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version"),
    )
    op.create_table(
        "risk_capital_accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("initial_capital", sa.Float(), nullable=False),
        sa.Column("available_cash", sa.Float(), nullable=False),
        sa.Column("reserved_capital", sa.Float(), nullable=False),
        sa.Column("used_capital", sa.Float(), nullable=False),
        sa.Column("realized_pnl", sa.Float(), nullable=False),
        sa.Column("unrealized_pnl", sa.Float(), nullable=False),
        sa.Column("total_equity", sa.Float(), nullable=False),
        sa.Column("max_equity", sa.Float(), nullable=False),
        sa.Column("current_drawdown_pct", sa.Float(), nullable=False),
        sa.Column("open_positions_count", sa.Integer(), nullable=False),
        sa.Column("daily_trades_count", sa.Integer(), nullable=False),
        sa.Column("daily_realized_pnl", sa.Float(), nullable=False),
        sa.Column("weekly_realized_pnl", sa.Float(), nullable=False),
        sa.Column("consecutive_losses", sa.Integer(), nullable=False),
        sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("research_only", sa.Boolean(), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_uid"),
    )
    op.create_table(
        "risk_capital_snapshots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("as_of_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_equity", sa.Float(), nullable=False),
        sa.Column("available_cash", sa.Float(), nullable=False),
        sa.Column("used_capital", sa.Float(), nullable=False),
        sa.Column("current_drawdown_pct", sa.Float(), nullable=False),
        sa.Column("daily_realized_pnl", sa.Float(), nullable=False),
        sa.Column("open_exposure_inr", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["risk_capital_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_risk_capital_snapshots_account_id", "risk_capital_snapshots", ["account_id"])
    op.create_table(
        "risk_kill_switch_states",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_uid"], ["risk_capital_accounts.account_uid"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_uid"),
    )
    op.create_table(
        "risk_kill_switch_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("previous_state", sa.String(length=32), nullable=False),
        sa.Column("new_state", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("authorized_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_risk_kill_switch_events_account_uid", "risk_kill_switch_events", ["account_uid"])
    op.create_table(
        "risk_trade_evaluations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("evaluation_uid", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("decision_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("as_of_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("strategy_name", sa.String(length=64), nullable=True),
        sa.Column("strategy_direction", sa.String(length=24), nullable=False),
        sa.Column("source_episode_key", sa.String(length=128), nullable=False),
        sa.Column("ml_model_uid", sa.String(length=64), nullable=False),
        sa.Column("ml_policy_version", sa.String(length=32), nullable=False),
        sa.Column("raw_movement_score", sa.Float(), nullable=True),
        sa.Column("ml_threshold", sa.Float(), nullable=True),
        sa.Column("contract_symbol", sa.String(length=64), nullable=True),
        sa.Column("lot_size", sa.Integer(), nullable=True),
        sa.Column("permissible_lots", sa.Integer(), nullable=False),
        sa.Column("net_risk_reward", sa.Float(), nullable=True),
        sa.Column("risk_decision", sa.String(length=24), nullable=False),
        sa.Column("rejection_reasons_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("details_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("evaluation_uid"),
        sa.UniqueConstraint(
            "mode",
            "config_version",
            "decision_timestamp",
            "source_episode_key",
            "ml_policy_version",
            name="uq_risk_eval_episode",
        ),
    )
    op.create_index("ix_risk_trade_evaluations_decision_timestamp", "risk_trade_evaluations", ["decision_timestamp"])
    op.create_table(
        "risk_trade_proposals",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("proposal_uid", sa.String(length=64), nullable=False),
        sa.Column("evaluation_id", sa.BigInteger(), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("decision_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_episode_key", sa.String(length=128), nullable=False),
        sa.Column("ml_policy_version", sa.String(length=32), nullable=False),
        sa.Column("contract_symbol", sa.String(length=64), nullable=False),
        sa.Column("option_type", sa.String(length=8), nullable=False),
        sa.Column("strike_price", sa.Float(), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("lots", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("stop_loss_price", sa.Float(), nullable=False),
        sa.Column("target_price", sa.Float(), nullable=False),
        sa.Column("estimated_charges_inr", sa.Float(), nullable=False),
        sa.Column("estimated_slippage_inr", sa.Float(), nullable=False),
        sa.Column("required_capital_inr", sa.Float(), nullable=False),
        sa.Column("net_risk_inr", sa.Float(), nullable=False),
        sa.Column("net_reward_inr", sa.Float(), nullable=False),
        sa.Column("net_risk_reward", sa.Float(), nullable=False),
        sa.Column("max_premium_at_risk_inr", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["evaluation_id"], ["risk_trade_evaluations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("proposal_uid"),
        sa.UniqueConstraint(
            "mode",
            "decision_timestamp",
            "source_episode_key",
            "ml_policy_version",
            name="uq_risk_prop_episode",
        ),
    )
    op.create_index("ix_risk_trade_proposals_decision_timestamp", "risk_trade_proposals", ["decision_timestamp"])
    op.create_index("ix_risk_trade_proposals_evaluation_id", "risk_trade_proposals", ["evaluation_id"])
    op.create_table(
        "risk_exposure_snapshots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("as_of_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_capital_exposure_inr", sa.Float(), nullable=False),
        sa.Column("total_premium_exposure_inr", sa.Float(), nullable=False),
        sa.Column("exposure_pct", sa.Float(), nullable=False),
        sa.Column("open_positions_count", sa.Integer(), nullable=False),
        sa.Column("details_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_risk_exposure_snapshots_account_uid", "risk_exposure_snapshots", ["account_uid"])
    op.create_table(
        "risk_lifecycle_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("evaluation_id", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["evaluation_id"], ["risk_trade_evaluations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_risk_lifecycle_events_evaluation_id", "risk_lifecycle_events", ["evaluation_id"])
    op.create_table(
        "risk_audit_reports",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("report_uid", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("report_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("report_uid"),
    )
    op.create_table(
        "risk_replay_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("job_uid", sa.String(length=64), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("total_evaluated", sa.Integer(), nullable=False),
        sa.Column("approved_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.Column("data_quality_rejected_count", sa.Integer(), nullable=False),
        sa.Column("duration_sec", sa.Float(), nullable=True),
        sa.Column("peak_memory_mb", sa.Float(), nullable=True),
        sa.Column("summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_uid"),
    )


def downgrade() -> None:
    op.drop_table("risk_replay_jobs")
    op.drop_table("risk_audit_reports")
    op.drop_index("ix_risk_lifecycle_events_evaluation_id", table_name="risk_lifecycle_events")
    op.drop_table("risk_lifecycle_events")
    op.drop_index("ix_risk_exposure_snapshots_account_uid", table_name="risk_exposure_snapshots")
    op.drop_table("risk_exposure_snapshots")
    op.drop_index("ix_risk_trade_proposals_evaluation_id", table_name="risk_trade_proposals")
    op.drop_index("ix_risk_trade_proposals_decision_timestamp", table_name="risk_trade_proposals")
    op.drop_table("risk_trade_proposals")
    op.drop_index("ix_risk_trade_evaluations_decision_timestamp", table_name="risk_trade_evaluations")
    op.drop_table("risk_trade_evaluations")
    op.drop_index("ix_risk_kill_switch_events_account_uid", table_name="risk_kill_switch_events")
    op.drop_table("risk_kill_switch_events")
    op.drop_table("risk_kill_switch_states")
    op.drop_index("ix_risk_capital_snapshots_account_id", table_name="risk_capital_snapshots")
    op.drop_table("risk_capital_snapshots")
    op.drop_table("risk_capital_accounts")
    op.drop_table("risk_config_versions")
