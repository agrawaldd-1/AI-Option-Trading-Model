from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class DepthLevel(BaseModel):
    price: Decimal
    quantity: int = Field(ge=0)
    orders: int | None = None


class NormalizedQuote(BaseModel):
    """Canonical live quote and optional market depth snapshot."""

    provider: str
    symbol: str
    ltp: Decimal
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    close: Decimal | None = None
    volume: int | None = Field(default=None, ge=0)
    open_interest: int | None = Field(default=None, ge=0)
    best_bid: Decimal | None = None
    best_ask: Decimal | None = None
    bid_qty: int | None = Field(default=None, ge=0)
    ask_qty: int | None = Field(default=None, ge=0)
    bids: list[DepthLevel] = Field(default_factory=list)
    asks: list[DepthLevel] = Field(default_factory=list)
    quote_timestamp: datetime | None = None
