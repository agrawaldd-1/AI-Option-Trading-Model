from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FeatureDefinition(Base):
    """Persisted registry of indicator/feature definitions and versions."""

    __tablename__ = "feature_definitions"
    __table_args__ = (
        UniqueConstraint("indicator_id", "version", name="uq_feature_def_id_ver"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    indicator_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    warmup_periods: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    supported_timeframes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    output_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    requires_volume: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class FeatureSet(Base):
    """Versioned, parameter-hashed feature set configurations."""

    __tablename__ = "feature_sets"
    __table_args__ = (
        UniqueConstraint("name", "version", "param_hash", name="uq_feature_sets_name_ver_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    param_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class MarketFeature(Base):
    """Grouped, point-in-time-correct computed features per candle."""

    __tablename__ = "market_features"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "timeframe",
            "timestamp",
            "feature_version",
            name="uq_market_features_inst_tf_ts_ver",
        ),
        Index("ix_market_features_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False
    )
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    candle_close_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    source_dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    quality_status: Mapped[str] = mapped_column(String(24), nullable=False, default="VALID")

    # Core typed columns for fast querying
    ema_5: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    ema_21: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    sma_50: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    sma_200: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    adx_14: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    supertrend_direction: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rsi_14: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    macd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    macd_hist: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    atr_14: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    bb_bandwidth: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    vwap: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)

    features_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    unavailable_features: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class FeatureComputationJob(Base):
    """Tracks historical and incremental feature computation jobs & performance."""

    __tablename__ = "feature_computation_jobs"
    __table_args__ = (
        Index(
            "uq_feature_jobs_active_running",
            "instrument_id",
            "timeframe",
            "feature_version",
            unique=True,
            postgresql_where=text("status = 'RUNNING'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    feature_set_name: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(24), nullable=False)  # full, date_range, incremental
    instrument_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING", index=True)
    candles_processed: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    features_written: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    candles_per_second: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FeatureCheckpoint(Base):
    """Stores incremental computation state for resume & cancellation."""

    __tablename__ = "feature_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("feature_computation_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    last_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class FeatureQualityReport(Base):
    """Persists feature computation quality and warm-up validation metrics."""

    __tablename__ = "feature_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("feature_computation_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    total_rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    warmup_nan_rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    unexpected_nan_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    inf_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    unavailable_feature_groups: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    leakage_check_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
