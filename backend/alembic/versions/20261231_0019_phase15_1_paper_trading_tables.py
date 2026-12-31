"""phase15_1_paper_trading_tables

Revision ID: 20261231_0019
Revises: 20261223_0018
Create Date: 2026-12-31 10:30:00.000000+00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261231_0019"
down_revision: Union[str, None] = "20261223_0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "paper_accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("risk_account_uid", sa.String(length=64), nullable=False),
        sa.Column("risk_config_version", sa.String(length=32), nullable=False),
        sa.Column("initial_capital", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("available_cash", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("reserved_capital", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("position_cost_basis", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unrealized_pnl", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("total_equity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("total_charges_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("peak_equity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("current_drawdown_pct", sa.Numeric(precision=10, scale=6), nullable=False),
        sa.Column("daily_realized_pnl", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("weekly_realized_pnl", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("daily_trades_count", sa.Integer(), nullable=False),
        sa.Column("open_positions_count", sa.Integer(), nullable=False),
        sa.Column("current_session_date_ist", sa.Date(), nullable=True),
        sa.Column("current_week_start_ist", sa.Date(), nullable=True),
        sa.Column("paper_only", sa.Boolean(), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("initial_capital > 0", name="ck_paper_acc_init_cap_pos"),
        sa.CheckConstraint("available_cash >= 0", name="ck_paper_acc_avail_nonneg"),
        sa.CheckConstraint("reserved_capital >= 0", name="ck_paper_acc_res_nonneg"),
        sa.CheckConstraint("position_cost_basis >= 0", name="ck_paper_acc_cost_nonneg"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_uid"),
    )
    op.create_index("ix_paper_accounts_risk_account_uid", "paper_accounts", ["risk_account_uid"], unique=False)

    op.create_table(
        "paper_orders",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("order_uid", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("proposal_uid", sa.String(length=64), nullable=True),
        sa.Column("strategy_decision_id", sa.BigInteger(), nullable=True),
        sa.Column("ml_decision_log_id", sa.BigInteger(), nullable=True),
        sa.Column("source_episode_key", sa.String(length=128), nullable=True),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("contract_symbol", sa.String(length=64), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("order_type", sa.String(length=24), nullable=False),
        sa.Column("requested_qty", sa.Integer(), nullable=False),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("reserved_amount_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("rejection_reason", sa.String(length=128), nullable=True),
        sa.Column("decision_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("eligible_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("quote_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provenance_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("paper_only", sa.Boolean(), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "idempotency_key", name="uq_paper_ord_acc_idem"),
        sa.UniqueConstraint("order_uid"),
    )
    op.create_index("ix_paper_orders_acc_status", "paper_orders", ["account_id", "status"], unique=False)
    op.create_index("ix_paper_orders_account_id", "paper_orders", ["account_id"], unique=False)
    op.create_index("ix_paper_orders_proposal_uid", "paper_orders", ["proposal_uid"], unique=False)
    op.create_index("ix_paper_orders_source_episode_key", "paper_orders", ["source_episode_key"], unique=False)

    op.create_table(
        "paper_fills",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("fill_uid", sa.String(length=64), nullable=False),
        sa.Column("contract_symbol", sa.String(length=64), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("fill_qty", sa.Integer(), nullable=False),
        sa.Column("fill_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("gross_value_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("slippage_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("charges_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("quote_event_uid", sa.String(length=64), nullable=True),
        sa.Column("quote_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fill_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_id"], ["paper_orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fill_uid"),
    )
    op.create_index("ix_paper_fills_account_id", "paper_fills", ["account_id"], unique=False)
    op.create_index("ix_paper_fills_order_id", "paper_fills", ["order_id"], unique=False)

    op.create_table(
        "paper_positions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("position_uid", sa.String(length=64), nullable=False),
        sa.Column("entry_order_id", sa.BigInteger(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("contract_symbol", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("open_qty", sa.Integer(), nullable=False),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("avg_entry_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("cost_basis_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("entry_charges_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("stop_loss_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("target_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("last_mark_price", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("unrealized_pnl_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("realized_pnl_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("source_episode_key", sa.String(length=128), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["entry_order_id"], ["paper_orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("position_uid"),
    )
    op.create_index("ix_paper_positions_acc_status", "paper_positions", ["account_id", "status"], unique=False)
    op.create_index("ix_paper_positions_account_id", "paper_positions", ["account_id"], unique=False)
    op.create_index("ix_paper_positions_entry_order_id", "paper_positions", ["entry_order_id"], unique=False)
    op.create_index("ix_paper_positions_source_episode_key", "paper_positions", ["source_episode_key"], unique=False)

    op.create_table(
        "paper_trades",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("position_id", sa.BigInteger(), nullable=False),
        sa.Column("trade_uid", sa.String(length=64), nullable=False),
        sa.Column("contract_symbol", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("entry_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("exit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("gross_pnl_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("total_charges_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("net_pnl_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("exit_reason", sa.String(length=64), nullable=False),
        sa.Column("strategy_name", sa.String(length=64), nullable=False),
        sa.Column("source_episode_key", sa.String(length=128), nullable=True),
        sa.Column("ml_model_uid", sa.String(length=64), nullable=False),
        sa.Column("ml_raw_score", sa.Float(), nullable=True),
        sa.Column("proposal_uid", sa.String(length=64), nullable=True),
        sa.Column("entry_quote_uid", sa.String(length=64), nullable=True),
        sa.Column("exit_quote_uid", sa.String(length=64), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("session_date_ist", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["position_id"], ["paper_positions.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trade_uid"),
    )
    op.create_index("ix_paper_trades_acc_sess", "paper_trades", ["account_id", "session_date_ist"], unique=False)
    op.create_index("ix_paper_trades_account_id", "paper_trades", ["account_id"], unique=False)
    op.create_index("ix_paper_trades_position_id", "paper_trades", ["position_id"], unique=False)

    op.create_table(
        "paper_daily_summaries",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("session_date_ist", sa.Date(), nullable=False),
        sa.Column("opening_equity_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("closing_equity_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("realized_pnl_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unrealized_pnl_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("total_charges_inr", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("trades_count", sa.Integer(), nullable=False),
        sa.Column("winning_trades", sa.Integer(), nullable=False),
        sa.Column("losing_trades", sa.Integer(), nullable=False),
        sa.Column("max_drawdown_pct", sa.Numeric(precision=10, scale=6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "session_date_ist", name="uq_paper_daily_acc_date"),
    )
    op.create_index("ix_paper_daily_summaries_account_id", "paper_daily_summaries", ["account_id"], unique=False)

    op.create_table(
        "paper_position_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("position_id", sa.BigInteger(), nullable=False),
        sa.Column("event_uid", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=True),
        sa.Column("new_status", sa.String(length=24), nullable=False),
        sa.Column("price", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("details_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("event_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["position_id"], ["paper_positions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_uid"),
    )
    op.create_index("ix_paper_position_events_account_id", "paper_position_events", ["account_id"], unique=False)
    op.create_index("ix_paper_position_events_position_id", "paper_position_events", ["position_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_paper_position_events_position_id", table_name="paper_position_events")
    op.drop_index("ix_paper_position_events_account_id", table_name="paper_position_events")
    op.drop_table("paper_position_events")

    op.drop_index("ix_paper_daily_summaries_account_id", table_name="paper_daily_summaries")
    op.drop_table("paper_daily_summaries")

    op.drop_index("ix_paper_trades_position_id", table_name="paper_trades")
    op.drop_index("ix_paper_trades_account_id", table_name="paper_trades")
    op.drop_index("ix_paper_trades_acc_sess", table_name="paper_trades")
    op.drop_table("paper_trades")

    op.drop_index("ix_paper_positions_source_episode_key", table_name="paper_positions")
    op.drop_index("ix_paper_positions_entry_order_id", table_name="paper_positions")
    op.drop_index("ix_paper_positions_account_id", table_name="paper_positions")
    op.drop_index("ix_paper_positions_acc_status", table_name="paper_positions")
    op.drop_table("paper_positions")

    op.drop_index("ix_paper_fills_order_id", table_name="paper_fills")
    op.drop_index("ix_paper_fills_account_id", table_name="paper_fills")
    op.drop_table("paper_fills")

    op.drop_index("ix_paper_orders_source_episode_key", table_name="paper_orders")
    op.drop_index("ix_paper_orders_proposal_uid", table_name="paper_orders")
    op.drop_index("ix_paper_orders_account_id", table_name="paper_orders")
    op.drop_index("ix_paper_orders_acc_status", table_name="paper_orders")
    op.drop_table("paper_orders")

    op.drop_index("ix_paper_accounts_risk_account_uid", table_name="paper_accounts")
    op.drop_table("paper_accounts")
