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


class PatternDefinitionModel(Base):
    """Persisted candlestick pattern definitions and rule hashes."""

    __tablename__ = "pattern_definitions"
    __table_args__ = (
        UniqueConstraint("pattern_name", "version", "configuration_hash", name="uq_pattern_def_name_ver_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pattern_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    pattern_family: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    required_candles: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class DetectedPattern(Base):
    """Persisted candlestick pattern detections and current lifecycle state."""

    __tablename__ = "detected_patterns"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "timeframe",
            "pattern_definition_id",
            "pattern_end_timestamp",
            "pattern_version",
            "feature_version",
            "dataset_version",
            name="uq_detected_patterns_inst_tf_def_end_vers",
        ),
        Index("ix_detected_patterns_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False
    )
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    pattern_definition_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pattern_definitions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    pattern_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    pattern_version: Mapped[str] = mapped_column(String(32), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.1")
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")

    pattern_start_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pattern_end_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    pattern_high: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    pattern_low: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    confirmation_level: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    invalidation_level: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)

    context_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNAVAILABLE", index=True)
    confirmation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING_CONFIRMATION", index=True
    )
    breakout_direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    geometry_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(24), nullable=False, default="VALID")
    evidence_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class PatternLifecycleEvent(Base):
    """Immutable lifecycle transitions for detected patterns."""

    __tablename__ = "pattern_lifecycle_events"
    __table_args__ = (
        UniqueConstraint("pattern_id", "event_type", "event_timestamp", name="uq_pattern_lifecycle_pat_type_ts"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    pattern_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("detected_patterns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    previous_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    event_evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class PatternDetectionJob(Base):
    """Tracks historical pattern replay jobs and performance."""

    __tablename__ = "pattern_detection_jobs"
    __table_args__ = (
        Index(
            "uq_pattern_jobs_active_running",
            "instrument_id",
            "timeframe",
            "configuration_version",
            unique=True,
            postgresql_where=text("status = 'RUNNING'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    instrument_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    job_status: Mapped[str] = mapped_column("status", String(24), nullable=False, default="RUNNING", index=True)
    processed_candles: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    detected_patterns_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    computation_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PatternQualityReport(Base):
    """Quality and prefix-parity audit results for a pattern replay job."""

    __tablename__ = "pattern_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pattern_detection_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    total_processed_candles: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    rejected_candles: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    unexpected_missing_values: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    duplicate_detections: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    detection_timestamp_violations: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    confirmation_timestamp_violations: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    prefix_parity_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quality_audit_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PASSED")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
