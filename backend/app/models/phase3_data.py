from datetime import datetime, timezone
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, JSON, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DatasetInventory(Base):
    """Stores audited local dataset metadata, SHA-256 checksums, and coverage."""

    __tablename__ = "dataset_inventory"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_path: Mapped[str] = mapped_column(String(256), nullable=False, unique=True, index=True)
    file_name: Mapped[str] = mapped_column(String(128), nullable=False)
    file_format: Mapped[str] = mapped_column(String(16), nullable=False)
    dataset_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    row_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    columns: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    earliest_timestamp: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_timestamp: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    audited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class IngestionCheckpoint(Base):
    """Tracks chunked bulk-ingestion checkpoints for resume and safe cancellation."""

    __tablename__ = "ingestion_checkpoints"
    __table_args__ = (
        Index(
            "uq_ingestion_checkpoints_active_running",
            "source_path",
            "dataset_category",
            unique=True,
            postgresql_where=text("status = 'RUNNING'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    source_path: Mapped[str] = mapped_column(String(256), nullable=False)
    source_checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dataset_category: Mapped[str] = mapped_column(String(32), nullable=False)
    total_rows_estimated: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    last_processed_row: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    inserted_rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    updated_rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    rejected_rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING", index=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class QuarantinedRecord(Base):
    """Stores rejected/suspicious market-data rows with exact reason instead of silent deletion."""

    __tablename__ = "quarantined_records"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    instrument_identifier: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    raw_row: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    quarantined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
