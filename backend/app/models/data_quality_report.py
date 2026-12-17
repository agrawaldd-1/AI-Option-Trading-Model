from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DataQualityReport(Base):
    """Persists validation results for each ingestion batch."""

    __tablename__ = "data_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ingestion_job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_identifier: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    total_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_timestamp_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invalid_ohlc_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    zero_volume_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_oi_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_greeks_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gap_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    validation_status: Mapped[str] = mapped_column(String(24), nullable=False, default="VALID")
    report_details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
