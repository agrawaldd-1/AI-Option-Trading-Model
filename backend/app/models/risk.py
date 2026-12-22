from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RiskConfigVersion(Base):
    __tablename__ = "risk_config_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    config_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    simulated_research_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    live_trading_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskCapitalAccount(Base):
    __tablename__ = "risk_capital_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    initial_capital: Mapped[float] = mapped_column(Float, nullable=False)
    available_cash: Mapped[float] = mapped_column(Float, nullable=False)
    reserved_capital: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    used_capital: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    realized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    unrealized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_equity: Mapped[float] = mapped_column(Float, nullable=False)
    max_equity: Mapped[float] = mapped_column(Float, nullable=False)
    current_drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    open_positions_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    daily_trades_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    daily_realized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    weekly_realized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    consecutive_losses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    research_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskCapitalSnapshot(Base):
    __tablename__ = "risk_capital_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("risk_capital_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    as_of_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_equity: Mapped[float] = mapped_column(Float, nullable=False)
    available_cash: Mapped[float] = mapped_column(Float, nullable=False)
    used_capital: Mapped[float] = mapped_column(Float, nullable=False)
    current_drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False)
    daily_realized_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    open_exposure_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class RiskKillSwitchState(Base):
    __tablename__ = "risk_kill_switch_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_uid: Mapped[str] = mapped_column(String(64), ForeignKey("risk_capital_accounts.account_uid", ondelete="CASCADE"), unique=True, nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="SYSTEM")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskKillSwitchEvent(Base):
    __tablename__ = "risk_kill_switch_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    previous_state: Mapped[str] = mapped_column(String(32), nullable=False)
    new_state: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    authorized_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskTradeEvaluation(Base):
    __tablename__ = "risk_trade_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "mode",
            "config_version",
            "account_uid",
            "decision_timestamp",
            "source_episode_key",
            "ml_model_uid",
            "ml_policy_version",
            name="uq_risk_eval_episode_v2",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    evaluation_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    decision_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    as_of_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    strategy_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    strategy_direction: Mapped[str] = mapped_column(String(24), nullable=False)
    source_episode_key: Mapped[str] = mapped_column(String(128), nullable=False)
    ml_model_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    ml_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_movement_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    ml_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    contract_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lot_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    permissible_lots: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    net_risk_reward: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_decision: Mapped[str] = mapped_column(String(24), nullable=False)
    rejection_reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    details_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskTradeProposal(Base):
    __tablename__ = "risk_trade_proposals"
    __table_args__ = (
        UniqueConstraint(
            "mode",
            "config_version",
            "account_uid",
            "decision_timestamp",
            "source_episode_key",
            "ml_model_uid",
            "ml_policy_version",
            name="uq_risk_prop_episode_v2",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    proposal_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    evaluation_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("risk_trade_evaluations.id", ondelete="CASCADE"), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False, default="SIM_RESEARCH_DEFAULT")
    decision_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    source_episode_key: Mapped[str] = mapped_column(String(128), nullable=False)
    ml_model_uid: Mapped[str] = mapped_column(String(64), nullable=False, default="full_99_baseline_control_binary_lr_906a5473")
    ml_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    contract_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    option_type: Mapped[str] = mapped_column(String(8), nullable=False)
    strike_price: Mapped[float] = mapped_column(Float, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False)
    lots: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss_price: Mapped[float] = mapped_column(Float, nullable=False)
    target_price: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_charges_inr: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_slippage_inr: Mapped[float] = mapped_column(Float, nullable=False)
    required_capital_inr: Mapped[float] = mapped_column(Float, nullable=False)
    net_risk_inr: Mapped[float] = mapped_column(Float, nullable=False)
    net_reward_inr: Mapped[float] = mapped_column(Float, nullable=False)
    net_risk_reward: Mapped[float] = mapped_column(Float, nullable=False)
    max_premium_at_risk_inr: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PROPOSED_RESEARCH_ONLY")
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskExposureSnapshot(Base):
    __tablename__ = "risk_exposure_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    as_of_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_capital_exposure_inr: Mapped[float] = mapped_column(Float, nullable=False)
    total_premium_exposure_inr: Mapped[float] = mapped_column(Float, nullable=False)
    exposure_pct: Mapped[float] = mapped_column(Float, nullable=False)
    open_positions_count: Mapped[int] = mapped_column(Integer, nullable=False)
    details_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class RiskLifecycleEvent(Base):
    __tablename__ = "risk_lifecycle_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("risk_trade_evaluations.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskAuditReport(Base):
    __tablename__ = "risk_audit_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    report_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RiskReplayJob(Base):
    __tablename__ = "risk_replay_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    total_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    data_quality_rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    summary_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
