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


class SetupDefinitionModel(Base):
    """Immutable versioned intraday setup definitions."""

    __tablename__ = "setup_definitions"
    __table_args__ = (
        UniqueConstraint("setup_name", "version", "configuration_hash", name="uq_setup_def_name_ver_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    setup_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    setup_group: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    directional_hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    required_regime: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class DetectedSetup(Base):
    """Persisted historical intraday setup detections and lifecycle states."""

    __tablename__ = "detected_setups"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "timeframe", "setup_definition_id", "detected_at", "setup_version", "feature_version", "dataset_version",
            name="uq_detected_setups_identity",
        ),
        Index("ix_detected_setups_inst_tf_avail", "instrument_id", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    setup_definition_id: Mapped[int] = mapped_column(Integer, ForeignKey("setup_definitions.id", ondelete="RESTRICT"), nullable=False, index=True)
    setup_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    setup_version: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_CONFIRMATION", index=True)
    reference_level: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    confirmation_level: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    invalidation_level: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    higher_timeframe_context: Mapped[str] = mapped_column(String(24), nullable=False, default="UNCERTAIN")
    related_pattern_ids_json: Mapped[list[int]] = mapped_column(JSONB, nullable=False, default=list)
    related_structure_event_ids_json: Mapped[list[int]] = mapped_column(JSONB, nullable=False, default=list)
    related_zone_ids_json: Mapped[list[int]] = mapped_column(JSONB, nullable=False, default=list)
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.1")
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    confidence_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(24), nullable=False, default="VALID")
    evidence_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    unavailable_reasons_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class SetupLifecycleEvent(Base):
    """Immutable lifecycle transitions for detected setups."""

    __tablename__ = "setup_lifecycle_events"
    __table_args__ = (
        UniqueConstraint("setup_id", "event_type", "event_timestamp", name="uq_setup_lifecycle_identity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    setup_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("detected_setups.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    previous_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    event_evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class SetupDetectionJob(Base):
    """Tracks intraday setup historical replay jobs."""

    __tablename__ = "setup_detection_jobs"
    __table_args__ = (
        Index(
            "uq_setup_jobs_active_running",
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
    detected_setups_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    computation_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
