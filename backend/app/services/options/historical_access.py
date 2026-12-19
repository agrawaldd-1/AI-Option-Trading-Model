from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.market_data.services.normalization import to_ist
from app.market_data.services.trading_calendar import list_expected_trading_days
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.services.options.configuration import OptionsAnalysisConfig
from app.services.options.expiry_calendar import compute_eod_available_at


def get_point_in_time_eod_date(
    db: Session,
    underlying: str,
    as_of_timestamp: datetime,
    config: OptionsAnalysisConfig,
    allow_lagged_context: bool = True,
) -> tuple[date | None, bool]:
    """
    Resolve the latest EOD trading date whose EOD data (available_at = 18:00 IST) is <= as_of_timestamp.
    Enforces max_eod_lagged_sessions using the NSE trading calendar.
    Same-day EOD data is strictly inaccessible before 18:00 IST.
    Returns (trading_date, is_lagged_context).
    """
    as_of_ist = to_ist(as_of_timestamp)
    today_ist = as_of_ist.date()

    rows = list(
        db.execute(
            select(MarketCandle.timestamp)
            .join(Instrument, Instrument.id == MarketCandle.instrument_id)
            .where(
                Instrument.instrument_type == "OPTION",
                Instrument.underlying == underlying,
                MarketCandle.timeframe == "1d",
                MarketCandle.quality_status == "VALID",
                MarketCandle.timestamp <= as_of_timestamp,
            )
            .distinct()
            .order_by(MarketCandle.timestamp.desc())
            .limit(10)
        )
        .scalars()
        .all()
    )
    for ts in rows:
        d = to_ist(ts).date()
        avail = compute_eod_available_at(
            d,
            config.eod_publication.availability_ist_hour,
            config.eod_publication.availability_ist_minute,
        )
        if avail <= as_of_timestamp:
            is_lagged = d < today_ist
            if is_lagged:
                if not allow_lagged_context:
                    return None, False
                lag_sessions = len(list_expected_trading_days(d + timedelta(days=1), today_ist))
                if lag_sessions > config.quote_staleness.max_eod_lagged_sessions:
                    return None, False
            return d, is_lagged
    return None, False


def get_point_in_time_spot_price(
    db: Session,
    symbol: str,
    trading_date: date,
    as_of_timestamp: datetime | None = None,
) -> tuple[float | None, datetime | None]:
    """
    Fetch contemporaneous NIFTY spot 1d close strictly for trading_date (no artificial forward-fill beyond dataset end).
    """
    row = db.execute(
        select(MarketCandle.close, MarketCandle.timestamp)
        .join(Instrument, Instrument.id == MarketCandle.instrument_id)
        .where(
            Instrument.symbol == symbol,
            MarketCandle.timeframe == "1d",
            MarketCandle.quality_status == "VALID",
            func.date(func.timezone("Asia/Kolkata", MarketCandle.timestamp)) == trading_date,
        )
        .limit(1)
    ).first()
    if row is None:
        return None, None
    spot_ts = row[1]
    if as_of_timestamp is not None and spot_ts > as_of_timestamp:
        return None, None
    return float(row[0]), spot_ts
