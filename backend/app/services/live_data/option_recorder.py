import math
from datetime import datetime, time, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.models.instrument import Instrument
from app.models.options_analysis import OptionQuote

IST = ZoneInfo("Asia/Kolkata")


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
    received_at: datetime | None = None,
    max_staleness_seconds: float = 60.0,
    data_source: str = "FYERS_LIVE_V3",
) -> dict[str, Any]:
    """
    Persist genuine live option quote into OptionQuote without fabricating depth,
    volume, OI, or lot size. Enforces finite prices, bid/ask quantities, freshness,
    and valid NSE trading session.
    """
    ex = exchange_timestamp if exchange_timestamp.tzinfo else exchange_timestamp.replace(tzinfo=timezone.utc)
    rec = received_at or available_at
    if rec.tzinfo is None:
        rec = rec.replace(tzinfo=timezone.utc)
    avail = available_at if available_at.tzinfo else available_at.replace(tzinfo=timezone.utc)
    if avail < rec:
        avail = rec

    if (ex - rec).total_seconds() > 5.0:
        return {"recorded": False, "reason": "FUTURE_EXCHANGE_TIMESTAMP"}
    if (rec - ex).total_seconds() > max_staleness_seconds:
        return {"recorded": False, "reason": "STALE_OPTION_QUOTE"}

    ist_dt = ex.astimezone(IST)
    if not is_nse_trading_day(ist_dt.date()) or not (time(9, 15) <= ist_dt.time() <= time(15, 30)):
        return {"recorded": False, "reason": "OUTSIDE_NSE_TRADING_SESSION"}

    if bid_price is None or ask_price is None:
        return {"recorded": False, "reason": "MISSING_BID_ASK"}
    if not math.isfinite(bid_price) or not math.isfinite(ask_price) or bid_price <= 0 or ask_price < bid_price:
        return {"recorded": False, "reason": "INVALID_OR_CROSSED_BID_ASK"}
    if bid_quantity is None or ask_quantity is None or bid_quantity < 0 or ask_quantity < 0:
        return {"recorded": False, "reason": "INVALID_BID_ASK_QUANTITY"}
    if ltp is not None and (not math.isfinite(ltp) or ltp <= 0):
        return {"recorded": False, "reason": "INVALID_LTP"}
    if volume is not None and volume < 0:
        return {"recorded": False, "reason": "NEGATIVE_VOLUME"}
    if open_interest is not None and open_interest < 0:
        return {"recorded": False, "reason": "NEGATIVE_OI"}

    inst = db.execute(select(Instrument).where(Instrument.id == instrument_id).limit(1)).scalar_one_or_none()
    if inst is None:
        return {"recorded": False, "reason": "UNKNOWN_INSTRUMENT_ID"}

    stmt = (
        pg_insert(OptionQuote)
        .values(
            instrument_id=instrument_id,
            exchange_timestamp=ex,
            available_at=avail,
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
    res = db.execute(stmt)
    db.commit()
    return {"recorded": True, "inserted": int(res.rowcount or 0) > 0}
