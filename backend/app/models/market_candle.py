from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MarketCandle(Base):
    """Normalized historical OHLCV + optional OI/IV/Greeks candles."""

    __tablename__ = "market_candles"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "timeframe",
            "timestamp",
            "provider",
            name="uq_market_candles_inst_tf_ts_prov",
        ),
        Index("ix_market_candles_inst_tf_ts", "instrument_id", "timeframe", "timestamp"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    settlement_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    open_interest: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    implied_volatility: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    delta: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    gamma: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    theta: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    vega: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    quality_status: Mapped[str] = mapped_column(String(24), nullable=False, default="VALID", index=True)
    tradability_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNKNOWN", index=True)
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
