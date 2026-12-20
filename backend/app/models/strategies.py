from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StrategyDefinitionModel(Base):
    __tablename__ = "strategy_definitions"
    __table_args__ = (UniqueConstraint("strategy_name", "version", "configuration_hash", name="uq_strat_def_ver_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    configuration_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class StrategySignal(Base):
    __tablename__ = "strategy_signals"
    __table_args__ = (
        UniqueConstraint("signal_uid", "strategy_version", "dataset_version", name="uq_strat_sig_uid_ver_ds"),
        Index("ix_strat_sig_avail_dec", "underlying", "available_at", "decision"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    signal_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    lifecycle_status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    signal_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    daily_trend: Mapped[str] = mapped_column(String(16), nullable=False)
    htf_bias: Mapped[str] = mapped_column(String(16), nullable=False)
    volatility_regime: Mapped[str] = mapped_column(String(32), nullable=False)
    research_profile: Mapped[str] = mapped_column(String(48), nullable=False, server_default="SPOT_RESEARCH_BASELINE", index=True)
    source_episode_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    invalidation_level: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_dataset_identities_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    supporting_evidence_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    conflicting_evidence_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    rejection_reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    strategy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class StrategySignalLifecycleEvent(Base):
    __tablename__ = "strategy_signal_lifecycle_events"
    __table_args__ = (UniqueConstraint("signal_id", "event_type", "event_timestamp", name="uq_strat_ev_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("strategy_signals.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    new_status: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class StrategyComputationJob(Base):
    __tablename__ = "strategy_computation_jobs"
    __table_args__ = (
        Index(
            "uq_strat_jobs_active_running",
            "underlying",
            "strategy_version",
            "research_profile",
            unique=True,
            postgresql_where=text("job_status = 'RUNNING'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    research_profile: Mapped[str] = mapped_column(String(48), nullable=False, server_default="SPOT_RESEARCH_BASELINE")
    job_status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    processed_bars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    signals_generated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    buy_ce_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    buy_pe_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    no_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    computation_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StrategyQualityReport(Base):
    __tablename__ = "strategy_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("strategy_computation_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    total_signals: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_signals: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp_violations: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_evidence_count: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_audit_status: Mapped[str] = mapped_column(String(24), nullable=False)
    report_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class StrategyDecisionLedger(Base):
    __tablename__ = "strategy_decision_ledger"
    __table_args__ = (
        UniqueConstraint(
            "underlying",
            "timeframe",
            "research_profile",
            "strategy_version",
            "dataset_version",
            "decision_timestamp",
            name="uq_strat_ledger_ts",
        ),
        Index("ix_strat_ledger_prof_dec", "underlying", "research_profile", "strategy_version", "decision"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    research_profile: Mapped[str] = mapped_column(String(48), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)
    decision_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    source_episode_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    rejection_reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    daily_trend: Mapped[str] = mapped_column(String(16), nullable=False)
    htf_bias: Mapped[str] = mapped_column(String(16), nullable=False)
    volatility_regime: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
