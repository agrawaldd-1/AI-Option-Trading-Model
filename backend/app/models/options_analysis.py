from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InstrumentMasterHistory(Base):
    """Effective-dated contract metadata history (lot size, tick size, listing/expiry dates)."""

    __tablename__ = "instrument_master_history"
    __table_args__ = (
        UniqueConstraint("instrument_id", "effective_from", "metadata_source", name="uq_imh_inst_eff_src"),
        Index("ix_imh_underlying_expiry", "underlying", "expiry_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(16), nullable=False, default="NSE")
    contract_identifier: Mapped[str] = mapped_column(String(128), nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    strike_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    option_type: Mapped[str] = mapped_column(String(4), nullable=False)
    lot_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tick_size: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    contract_listing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    metadata_source: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_version: Mapped[str] = mapped_column(String(32), nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class OptionChainSnapshot(Base):
    """Expiry-wise canonical options chain snapshot header (no duplication of raw 1.23M OHLCV rows)."""

    __tablename__ = "option_chain_snapshots"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "configuration_version", "dataset_version", name="uq_ocs_snap_ver_ds"),
        Index("ix_ocs_underlying_date_exp", "underlying", "trading_date", "expiry"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[str] = mapped_column(String(128), nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    trading_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    expiry: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    operating_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="HISTORICAL_EOD_RESEARCH")
    spot_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    spot_available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    coverage_status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    ce_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pe_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    strike_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    exchange_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    data_source: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)
    validation_issues_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


class OptionQuote(Base):
    """Intraday option quote snapshots with durable event identity and causal provenance."""

    __tablename__ = "option_quotes"
    __table_args__ = (
        UniqueConstraint("instrument_id", "event_uid", "data_source", name="uq_oq_event_uid"),
        Index("ix_oq_inst_exch_ts", "instrument_id", "exchange_timestamp"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    event_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    local_sequence: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    provider_sequence: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_traded_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    bid_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    ask_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    bid_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ask_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    open_interest: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    data_source: Mapped[str] = mapped_column(String(64), nullable=False)


class OptionChainAnalysis(Base):
    """Expiry-level OI, PCR, Max Pain, concentration, and IV surface metrics."""

    __tablename__ = "option_chain_analysis"
    __table_args__ = (
        UniqueConstraint("snapshot_db_id", "configuration_version", name="uq_oca_snap_ver"),
        Index("ix_oca_date_exp", "trading_date", "expiry"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    snapshot_db_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("option_chain_snapshots.id", ondelete="CASCADE"), nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry: Mapped[date] = mapped_column(Date, nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    total_call_oi: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_put_oi: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_call_volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_put_volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    pcr_oi: Mapped[float | None] = mapped_column(Float, nullable=True)
    pcr_volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    near_atm_pcr_oi: Mapped[float | None] = mapped_column(Float, nullable=True)
    pcr_oi_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_pain_strike: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    max_pain_status: Mapped[str] = mapped_column(String(32), nullable=False)
    atm_iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_move_points: Mapped[float | None] = mapped_column(Float, nullable=True)
    concentration_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    max_pain_curve_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    iv_surface_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)


class OptionContractDerivedMetric(Base):
    """Per-contract derived OI change, buildup, moneyness, BSM IV, and Greeks referencing instruments."""

    __tablename__ = "option_contract_derived_metrics"
    __table_args__ = (
        UniqueConstraint("instrument_id", "trading_date", "configuration_version", "dataset_version", name="uq_ocdm_inst_date_ver_ds"),
        Index("ix_ocdm_date_exp_strike", "trading_date", "expiry", "strike_price"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    snapshot_db_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("option_chain_snapshots.id", ondelete="CASCADE"), nullable=False)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry: Mapped[date] = mapped_column(Date, nullable=False)
    strike_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    option_type: Mapped[str] = mapped_column(String(4), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    abs_oi_change: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    pct_oi_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    buildup_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    moneyness_region: Mapped[str] = mapped_column(String(16), nullable=False)
    implied_volatility: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_status: Mapped[str] = mapped_column(String(32), nullable=False)
    delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    gamma: Mapped[float | None] = mapped_column(Float, nullable=True)
    theta_per_day: Mapped[float | None] = mapped_column(Float, nullable=True)
    vega_per_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    rho: Mapped[float | None] = mapped_column(Float, nullable=True)
    pricing_model: Mapped[str | None] = mapped_column(String(32), nullable=True)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)


class ContractSelectionRun(Base):
    """Persisted contract screening run with explainable status and zero execution authorization."""

    __tablename__ = "contract_selection_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    operating_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_option_type: Mapped[str | None] = mapped_column(String(4), nullable=True)
    decision_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    snapshot_available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    selection_status: Mapped[str] = mapped_column(String(40), nullable=False)
    rejection_reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ContractSelectionCandidate(Base):
    """Per-candidate eligibility and research suitability score for a selection run."""

    __tablename__ = "contract_selection_candidates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("contract_selection_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    expiry: Mapped[date] = mapped_column(Date, nullable=False)
    strike_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    option_type: Mapped[str] = mapped_column(String(4), nullable=False)
    eligibility_status: Mapped[str] = mapped_column(String(32), nullable=False)
    affordability_status: Mapped[str] = mapped_column(String(24), nullable=False)
    research_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    rejection_reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    supporting_evidence_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class OptionsComputationJob(Base):
    """Transactional job tracker with concurrent-job protection."""

    __tablename__ = "options_computation_jobs"
    __table_args__ = (
        Index(
            "uq_options_jobs_active_running",
            "underlying",
            "configuration_version",
            unique=True,
            postgresql_where=text("job_status = 'RUNNING'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    job_status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    processed_sessions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_contracts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reconstructed_snapshots: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    computation_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OptionsQualityReport(Base):
    """Quality audit report for options chain replay."""

    __tablename__ = "options_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("options_computation_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    total_snapshots: Mapped[int] = mapped_column(Integer, nullable=False)
    complete_chains: Mapped[int] = mapped_column(Integer, nullable=False)
    partial_chains: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_snapshots: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp_violations: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_audit_status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
