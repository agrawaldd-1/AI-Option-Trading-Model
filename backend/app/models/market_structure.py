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


class SwingPoint(Base):
    """Confirmed causal swing high/low points."""

    __tablename__ = "swing_points"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "timeframe", "swing_type", "pivot_timestamp", "structure_version", "dataset_version",
            name="uq_swing_points_identity",
        ),
        Index("ix_swing_points_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    swing_type: Mapped[str] = mapped_column(String(16), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    pivot_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmation_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    prominence_atr: Mapped[float | None] = mapped_column(Float, nullable=True)
    structure_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_protected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    structure_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.1")
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    evidence_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class MarketStructureEvent(Base):
    """HH, HL, LH, LL, EQH, EQL, BOS, CHoCH, Liquidity Sweeps, and Inducement events."""

    __tablename__ = "market_structure_events"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "timeframe", "event_type", "direction", "detected_at", "reference_level", "structure_version", "dataset_version",
            name="uq_ms_events_identity",
        ),
        Index("ix_ms_events_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    origin_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    reference_level: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    break_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    reference_swing_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("swing_points.id", ondelete="SET NULL"), nullable=True)
    prior_structure: Mapped[str] = mapped_column(String(24), nullable=False)
    resulting_structure: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="CONFIRMED")
    breach_depth: Mapped[float | None] = mapped_column(Float, nullable=True)
    rejection_strength: Mapped[float | None] = mapped_column(Float, nullable=True)
    sweep_kind: Mapped[str | None] = mapped_column(String(40), nullable=True)
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.1")
    structure_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    confidence_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(24), nullable=False, default="VALID")
    evidence_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class MarketZone(Base):
    """Supply, Demand, Order Block, Fair Value Gap, and Rejection Block zones."""

    __tablename__ = "market_zones"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "timeframe", "zone_type", "origin_start_timestamp", "detected_at", "structure_version", "dataset_version",
            name="uq_market_zones_identity",
        ),
        Index("ix_market_zones_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    zone_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    zone_high: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    zone_low: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    invalidation_level: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    origin_start_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    origin_end_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE", index=True)
    displacement_atr: Mapped[float | None] = mapped_column(Float, nullable=True)
    gap_points: Mapped[float | None] = mapped_column(Float, nullable=True)
    gap_atr: Mapped[float | None] = mapped_column(Float, nullable=True)
    fill_percentage: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    unfilled_high: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    unfilled_low: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    touch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_touch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_touch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    related_event_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("market_structure_events.id", ondelete="SET NULL"), nullable=True)
    structure_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    evidence_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class MarketZoneEvent(Base):
    """Immutable zone lifecycle events: CREATED, TESTED, PARTIALLY_FILLED, FILLED, INVALIDATED, EXPIRED."""

    __tablename__ = "market_zone_events"
    __table_args__ = (
        UniqueConstraint("zone_id", "event_type", "event_timestamp", name="uq_market_zone_events_identity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    zone_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("market_zones.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    previous_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    new_status: Mapped[str] = mapped_column(String(24), nullable=False)
    fill_percentage: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    event_evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class StructureStateSnapshot(Base):
    """Point-in-time market structure and premium/discount range snapshots."""

    __tablename__ = "structure_state_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "timeframe", "timestamp", "structure_version", "dataset_version",
            name="uq_structure_snapshots_identity",
        ),
        Index("ix_structure_snapshots_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    structure_state: Mapped[str] = mapped_column(String(24), nullable=False)
    last_swing_high: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    last_swing_low: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    protected_high: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    protected_low: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    premium_discount_zone: Mapped[str] = mapped_column(String(24), nullable=False, default="UNAVAILABLE")
    range_high: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    range_low: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    range_midpoint: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    range_available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    structure_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")


class StructureDetectionJob(Base):
    """Tracks market structure historical computation jobs."""

    __tablename__ = "structure_detection_jobs"
    __table_args__ = (
        Index(
            "uq_structure_jobs_active_running",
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
    swings_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    events_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    zones_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    computation_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StructureQualityReport(Base):
    """Quality and prefix-parity audit results for Phase 6 structure and setup replays."""

    __tablename__ = "structure_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("structure_detection_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    total_processed_candles: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    duplicate_swings: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    duplicate_setups: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    timestamp_violations: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    prefix_parity_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quality_audit_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PASSED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
