from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

SupportedTimeframe = Literal["1m", "5m", "15m", "1h", "1d"]


class NormalizedCandle(BaseModel):
    """Canonical OHLCV + optional derivatives fields for index and option candles."""

    provider: str
    symbol: str
    timeframe: SupportedTimeframe
    timestamp: datetime  # Always timezone-aware UTC
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    settlement_price: Decimal | None = None
    volume: int = Field(ge=0)
    open_interest: int | None = Field(default=None, ge=0)
    implied_volatility: Decimal | None = None
    delta: Decimal | None = None
    gamma: Decimal | None = None
    theta: Decimal | None = None
    vega: Decimal | None = None
    source_version: str = "v1"
    quality_status: Literal["VALID", "SUSPICIOUS", "REJECTED"] = "VALID"
    tradability_status: Literal["TRADED", "NO_TRADES", "UNKNOWN"] = "UNKNOWN"
