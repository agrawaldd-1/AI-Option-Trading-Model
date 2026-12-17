from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel


class NormalizedInstrument(BaseModel):
    """Canonical instrument / option contract representation."""

    provider: str
    provider_instrument_id: str
    exchange: str
    underlying: str
    symbol: str
    instrument_type: Literal["INDEX", "OPTION", "FUTURES", "EQUITY"]
    option_type: Literal["CE", "PE"] | None = None
    strike_price: Decimal | None = None
    expiry_date: date | None = None
    lot_size: int | None = None
    tick_size: Decimal | None = None
    metadata_source: str = "provider_api"
    last_updated: datetime | None = None
