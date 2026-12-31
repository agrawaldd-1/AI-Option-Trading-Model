from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PaperAccount(Base):
    __tablename__ = "paper_accounts"
    __table_args__ = (
        CheckConstraint("initial_capital > 0", name="ck_paper_acc_init_cap_pos"),
        CheckConstraint("available_cash >= 0", name="ck_paper_acc_avail_nonneg"),
        CheckConstraint("reserved_capital >= 0", name="ck_paper_acc_res_nonneg"),
        CheckConstraint("position_cost_basis >= 0", name="ck_paper_acc_cost_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    risk_account_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    risk_config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    initial_capital: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    available_cash: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    reserved_capital: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    position_cost_basis: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    realized_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    unrealized_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    total_equity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    total_charges_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    peak_equity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    current_drawdown_pct: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False, default=Decimal("0.000000"))
    daily_realized_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    weekly_realized_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    daily_trades_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    open_positions_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_session_date_ist: Mapped[date | None] = mapped_column(Date, nullable=True)
    current_week_start_ist: Mapped[date | None] = mapped_column(Date, nullable=True)
    paper_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperOrder(Base):
    __tablename__ = "paper_orders"
    __table_args__ = (
        UniqueConstraint("account_id", "idempotency_key", name="uq_paper_ord_acc_idem"),
        Index("ix_paper_orders_acc_status", "account_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("paper_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    order_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    proposal_uid: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    strategy_decision_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ml_decision_log_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_episode_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True)
    contract_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    order_type: Mapped[str] = mapped_column(String(24), nullable=False, default="RESERVATION")
    requested_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reserved_amount_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RESERVED")
    rejection_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    eligible_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    quote_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provenance_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    paper_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperFill(Base):
    __tablename__ = "paper_fills"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("paper_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("paper_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    fill_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    contract_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    fill_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    fill_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    gross_value_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    slippage_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    charges_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    quote_event_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quote_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fill_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperPosition(Base):
    __tablename__ = "paper_positions"
    __table_args__ = (Index("ix_paper_positions_acc_status", "account_id", "status"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("paper_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    position_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    entry_order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("paper_orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True)
    contract_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    open_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False)
    avg_entry_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    cost_basis_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    entry_charges_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    stop_loss_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    target_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    last_mark_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    unrealized_pnl_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    realized_pnl_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    source_episode_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperTrade(Base):
    __tablename__ = "paper_trades"
    __table_args__ = (Index("ix_paper_trades_acc_sess", "account_id", "session_date_ist"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("paper_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    position_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("paper_positions.id", ondelete="RESTRICT"), nullable=False, index=True)
    trade_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    contract_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    exit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    gross_pnl_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    total_charges_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    net_pnl_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    exit_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    source_episode_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ml_model_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    ml_raw_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    proposal_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_quote_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    exit_quote_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    session_date_ist: Mapped[date] = mapped_column(Date, nullable=False)


class PaperDailySummary(Base):
    __tablename__ = "paper_daily_summaries"
    __table_args__ = (UniqueConstraint("account_id", "session_date_ist", name="uq_paper_daily_acc_date"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("paper_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    session_date_ist: Mapped[date] = mapped_column(Date, nullable=False)
    opening_equity_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    closing_equity_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    realized_pnl_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    unrealized_pnl_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    total_charges_inr: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    trades_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    winning_trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    losing_trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_drawdown_pct: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False, default=Decimal("0.000000"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperPositionEvent(Base):
    __tablename__ = "paper_position_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("paper_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    position_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("paper_positions.id", ondelete="CASCADE"), nullable=False, index=True)
    event_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    new_status: Mapped[str] = mapped_column(String(24), nullable=False)
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    details_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperSession(Base):
    __tablename__ = "paper_sessions"
    __table_args__ = (UniqueConstraint("account_uid", "session_date_ist", name="uq_paper_sess_acc_date"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    session_date_ist: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="NOT_AUTHORIZED")
    authorized_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    reconciliation_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    paper_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperReconciliationReport(Base):
    __tablename__ = "paper_reconciliation_reports"
    __table_args__ = (Index("ix_paper_recon_acc_date", "account_uid", "session_date_ist"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    report_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    session_date_ist: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    mismatches_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    reconstructed_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperWorkerLease(Base):
    __tablename__ = "paper_worker_leases"
    __table_args__ = (UniqueConstraint("worker_name", "account_uid", name="uq_paper_worker_lease"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    worker_name: Mapped[str] = mapped_column(String(64), nullable=False)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PaperNotificationOutbox(Base):
    __tablename__ = "paper_notification_outbox"
    __table_args__ = (
        Index("ix_paper_notif_status_retry", "status", "next_retry_at"),
        Index("ix_paper_notif_priority_id", "priority", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    outbox_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    claimed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claim_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
