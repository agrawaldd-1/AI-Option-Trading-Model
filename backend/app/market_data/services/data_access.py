from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from app.market_data.services.normalization import ensure_utc
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle

# EOD Bhavcopy settlement data is published after market close (~18:00 IST = 15:30 + 2h30m)
EOD_PUBLICATION_DELAY = timedelta(hours=2, minutes=30)

TIMEFRAME_CLOSE_OFFSET = {
    "1m": timedelta(minutes=1),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "1d": timedelta(0),
}


class HistoricalDataAccessService:
    """Unified, point-in-time historical data access layer for strategies and ML."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_candles(
        self,
        instrument_id: int,
        timeframe: str,
        start_ts: datetime | None = None,
        end_ts: datetime | None = None,
        as_of_timestamp: datetime | None = None,
        valid_only: bool = True,
        tradable_only: bool = False,
        limit: int = 5000,
    ) -> list[MarketCandle]:
        stmt = select(MarketCandle).where(
            MarketCandle.instrument_id == instrument_id,
            MarketCandle.timeframe == timeframe,
        )
        if valid_only:
            stmt = stmt.where(MarketCandle.quality_status == "VALID")
        if tradable_only:
            stmt = stmt.where(MarketCandle.tradability_status == "TRADED")
        if start_ts is not None:
            stmt = stmt.where(MarketCandle.timestamp >= ensure_utc(start_ts))
        if end_ts is not None:
            stmt = stmt.where(MarketCandle.timestamp <= ensure_utc(end_ts))
        if as_of_timestamp is not None:
            as_of_utc = ensure_utc(as_of_timestamp)
            bar_close_offset = case(
                (MarketCandle.timeframe == "1m", timedelta(minutes=1)),
                (MarketCandle.timeframe == "5m", timedelta(minutes=5)),
                (MarketCandle.timeframe == "15m", timedelta(minutes=15)),
                (
                    (MarketCandle.timeframe == "1h")
                    & (MarketCandle.source_version == "agg_5m_to_1h_session_end"),
                    timedelta(minutes=15),
                ),
                (MarketCandle.timeframe == "1h", timedelta(hours=1)),
                (
                    (MarketCandle.timeframe == "1d") & (MarketCandle.provider == "nse_bhavcopy"),
                    EOD_PUBLICATION_DELAY,
                ),
                else_=timedelta(0),
            )
            stmt = stmt.where(MarketCandle.timestamp + bar_close_offset <= as_of_utc)

        stmt = stmt.order_by(MarketCandle.timestamp.asc()).limit(limit)
        return list(self._db.execute(stmt).scalars().all())

    def get_options_by_expiry_and_strike(
        self,
        underlying: str = "NIFTY",
        expiry_date: date | None = None,
        strike_price: float | None = None,
        option_type: str | None = None,
        as_of_timestamp: datetime | None = None,
        tradable_only: bool = False,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(MarketCandle, Instrument)
            .join(Instrument, MarketCandle.instrument_id == Instrument.id)
            .where(
                Instrument.underlying == underlying,
                Instrument.instrument_type == "OPTION",
                MarketCandle.quality_status == "VALID",
            )
        )
        if expiry_date is not None:
            stmt = stmt.where(Instrument.expiry_date == expiry_date)
        if strike_price is not None:
            stmt = stmt.where(Instrument.strike_price == strike_price)
        if option_type is not None:
            stmt = stmt.where(Instrument.option_type == option_type.upper())
        if tradable_only:
            stmt = stmt.where(MarketCandle.tradability_status == "TRADED")
        if as_of_timestamp is not None:
            as_of_utc = ensure_utc(as_of_timestamp)
            bar_close_offset = case(
                (MarketCandle.timeframe == "1m", timedelta(minutes=1)),
                (MarketCandle.timeframe == "5m", timedelta(minutes=5)),
                (MarketCandle.timeframe == "15m", timedelta(minutes=15)),
                (
                    (MarketCandle.timeframe == "1h")
                    & (MarketCandle.source_version == "agg_5m_to_1h_session_end"),
                    timedelta(minutes=15),
                ),
                (MarketCandle.timeframe == "1h", timedelta(hours=1)),
                (
                    (MarketCandle.timeframe == "1d") & (MarketCandle.provider == "nse_bhavcopy"),
                    EOD_PUBLICATION_DELAY,
                ),
                else_=timedelta(0),
            )
            stmt = stmt.where(MarketCandle.timestamp + bar_close_offset <= as_of_utc)

        stmt = stmt.order_by(MarketCandle.timestamp.asc()).limit(limit)
        rows = self._db.execute(stmt).all()
        return [
            {
                "symbol": inst.symbol,
                "expiry_date": inst.expiry_date.isoformat() if inst.expiry_date else None,
                "strike_price": str(inst.strike_price),
                "option_type": inst.option_type,
                "timestamp": candle.timestamp.isoformat(),
                "timeframe": candle.timeframe,
                "open": str(candle.open),
                "high": str(candle.high),
                "low": str(candle.low),
                "close": str(candle.close),
                "settlement_price": (
                    str(candle.settlement_price)
                    if candle.settlement_price is not None
                    else None
                ),
                "volume": candle.volume,
                "open_interest": candle.open_interest,
                "tradability_status": candle.tradability_status,
            }
            for candle, inst in rows
        ]
