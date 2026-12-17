from datetime import datetime, timezone
from typing import Any

from sqlalchemy import BigInteger, DateTime, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RawMarketData(Base):
    """Immutable archive of raw provider API responses for auditability."""

    __tablename__ = "raw_market_data"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    endpoint: Mapped[str] = mapped_column(String(256), nullable=False)
    instrument_identifier: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    request_parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    response_payload: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSON, nullable=False)
    request_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    ingestion_batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
