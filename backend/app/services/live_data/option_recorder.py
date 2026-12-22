from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.options_analysis import OptionQuote


def record_live_option_quote(
    db: Session,
    *,
    instrument_id: int,
    exchange_timestamp: datetime,
    available_at: datetime,
    ltp: float | None,
    bid_price: float | None,
    ask_price: float | None,
    bid_quantity: int | None,
    ask_quantity: int | None,
    volume: int | None,
    open_interest: int | None,
    data_source: str = "FYERS_LIVE_V3",
) -> dict[str, Any]:
    """
    Persist genuine live option quote into OptionQuote without fabricating depth from volume.
    """
    if bid_price is None or ask_price is None or bid_price <= 0 or ask_price < bid_price:
        return {"recorded": False, "reason": "INVALID_OR_MISSING_BID_ASK"}
    stmt = (
        pg_insert(OptionQuote)
        .values(
            instrument_id=instrument_id,
            exchange_timestamp=exchange_timestamp,
            available_at=available_at,
            last_traded_price=Decimal(str(ltp)) if ltp is not None else None,
            bid_price=Decimal(str(bid_price)),
            ask_price=Decimal(str(ask_price)),
            bid_quantity=bid_quantity,
            ask_quantity=ask_quantity,
            volume=volume,
            open_interest=open_interest,
            data_source=data_source,
        )
        .on_conflict_do_nothing(constraint="uq_oq_inst_ts_src")
    )
    db.execute(stmt)
    db.commit()
    return {"recorded": True}
