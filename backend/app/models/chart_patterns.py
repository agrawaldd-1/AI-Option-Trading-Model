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


class ChartPatternDefinitionModel(Base):
    """Immutable versioned chart pattern definitions."""

    __tablename__ = "chart_pattern_definitions"
    __table_args__ = (
        UniqueConstraint("pattern_type", "version", "configuration_hash", name="uq_cp_def_type_ver_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pattern_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    direction_hypothesis: Mapped[str] = mapped_column(String(16), nullable=False)
    required_swings: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class DetectedChartPattern(Base):
    """Persisted causal chart pattern detections and current lifecycle state."""

    __tablename__ = "detected_chart_patterns"
    __table_args__ = (
        UniqueConstraint("pattern_uid", "dataset_version", name="uq_detected_cp_uid_ds"),
        Index("ix_detected_cp_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    pattern_uid: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    definition_id: Mapped[int] = mapped_column(Integer, ForeignKey("chart_pattern_definitions.id", ondelete="RESTRICT"), nullable=False)
    pattern_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    direction_hypothesis: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_CONFIRMATION", index=True)

    formation_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    formation_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    breakout_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    breakout_direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    retest_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NONE")

    reference_boundary: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    invalidation_level: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    pattern_height: Mapped[float | None] = mapped_column(Float, nullable=True)
    geometry_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_confirmation_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNAVAILABLE")

    evidence_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    conflicting_evidence_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    pattern_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.1")
    structure_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.1")
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")


class ChartPatternAnchor(Base):
    """Immutable structural swing anchors for a detected chart pattern."""

    __tablename__ = "chart_pattern_anchors"
    __table_args__ = (
        UniqueConstraint("chart_pattern_id", "role", "pivot_timestamp", name="uq_cp_anchor_identity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chart_pattern_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("detected_chart_patterns.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    swing_uid: Mapped[str] = mapped_column(String(128), nullable=False)
    swing_type: Mapped[str] = mapped_column(String(16), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    pivot_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmation_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ChartPatternBoundary(Base):
    """Frozen fitted trendlines, necklines, and support/resistance boundaries."""

    __tablename__ = "chart_pattern_boundaries"
    __table_args__ = (
        UniqueConstraint("chart_pattern_id", "boundary_name", name="uq_cp_boundary_identity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chart_pattern_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("detected_chart_patterns.id", ondelete="CASCADE"), nullable=False, index=True)
    boundary_name: Mapped[str] = mapped_column(String(32), nullable=False)
    slope: Mapped[float] = mapped_column(Float, nullable=False)
    intercept: Mapped[float] = mapped_column(Float, nullable=False)
    start_bar_index: Mapped[int] = mapped_column(Integer, nullable=False)
    end_bar_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    end_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    residual_atr: Mapped[float | None] = mapped_column(Float, nullable=True)
    touches: Mapped[int] = mapped_column(Integer, nullable=False, default=2)


class ChartPatternLifecycleEvent(Base):
    """Immutable lifecycle transitions for detected chart patterns."""

    __tablename__ = "chart_pattern_lifecycle_events"
    __table_args__ = (
        UniqueConstraint("chart_pattern_id", "event_type", "event_timestamp", name="uq_cp_lifecycle_identity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chart_pattern_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("detected_chart_patterns.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    previous_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger_close: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    reference_boundary: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    event_evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class ChartPatternDetectionJob(Base):
    """Tracks historical chart pattern replay jobs."""

    __tablename__ = "chart_pattern_detection_jobs"
    __table_args__ = (
        Index(
            "uq_cp_jobs_active_running",
            "instrument_id", "timeframe", "configuration_version",
            unique=True, postgresql_where=text("status = 'RUNNING'"),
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
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChartPatternQualityReport(Base):
    """Quality and distributed prefix-parity audit results for chart pattern replay jobs."""

    __tablename__ = "chart_pattern_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("chart_pattern_detection_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    total_processed_candles: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    duplicate_patterns: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    timestamp_violations: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    prefix_parity_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quality_audit_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PASSED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
