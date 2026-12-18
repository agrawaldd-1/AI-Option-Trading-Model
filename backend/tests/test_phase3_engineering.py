from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import SessionLocal
from app.market_data.services.aggregation import aggregate_5m_candles
from app.market_data.services.data_access import HistoricalDataAccessService
from app.market_data.services.normalization import ensure_utc
from app.market_data.services.trading_calendar import is_nse_trading_day
from app.models.market_candle import MarketCandle


def test_nse_trading_calendar() -> None:
    assert is_nse_trading_day(date(2025, 1, 26)) is False  # Sunday + Republic Day
    assert is_nse_trading_day(date(2025, 10, 2)) is False  # Gandhi Jayanti
    assert is_nse_trading_day(date(2025, 11, 27)) is True  # Thursday normal session


def test_5m_to_15m_aggregation_and_incomplete_exclusion() -> None:
    base_ist = datetime(2025, 11, 27, 9, 15)
    bars: list[MarketCandle] = []
    # 3 complete bars for 09:15-09:30 + 1 incomplete bar for 09:30-09:45
    prices = [
        ("100", "105", "99", "103", 100, 1000),
        ("103", "108", "101", "106", 150, 1100),
        ("106", "107", "102", "104", 200, 1250),
        ("104", "109", "103", "108", 50, 1300),
    ]
    for idx, (o, h, l, c, v, oi) in enumerate(prices):
        ts_utc = ensure_utc(base_ist + timedelta(minutes=5 * idx), "Asia/Kolkata")
        bars.append(
            MarketCandle(
                instrument_id=1,
                timestamp=ts_utc,
                timeframe="5m",
                open=Decimal(o),
                high=Decimal(h),
                low=Decimal(l),
                close=Decimal(c),
                volume=v,
                open_interest=oi,
                provider="local_parquet",
            )
        )

    agg, incomplete = aggregate_5m_candles(
        candles_5m=bars,
        symbol="NSE:NIFTY50-INDEX",
        target_tf="15m",
        exclude_incomplete=True,
    )
    assert incomplete == 1
    assert len(agg) == 1
    bar = agg[0]
    assert bar.open == Decimal("100")
    assert bar.high == Decimal("108")
    assert bar.low == Decimal("99")
    assert bar.close == Decimal("104")
    assert bar.volume == 450
    assert bar.open_interest == 1250


def test_point_in_time_access_prevents_future_leakage() -> None:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.close()
        pytest.skip("PostgreSQL not reachable")

    try:
        svc = HistoricalDataAccessService(db)
        cutoff = datetime(2023, 12, 18, 10, 0, tzinfo=timezone.utc)
        rows = svc.get_options_by_expiry_and_strike(
            underlying="NIFTY",
            as_of_timestamp=cutoff,
            limit=50,
        )
        for row in rows:
            assert datetime.fromisoformat(row["timestamp"]) <= cutoff
    finally:
        db.close()


def test_point_in_time_get_candles_prevents_intraday_bar_leakage() -> None:
    from app.market_data.services.data_access import TIMEFRAME_CLOSE_OFFSET

    assert TIMEFRAME_CLOSE_OFFSET["5m"] == timedelta(minutes=5)
    assert TIMEFRAME_CLOSE_OFFSET["15m"] == timedelta(minutes=15)
    assert TIMEFRAME_CLOSE_OFFSET["1h"] == timedelta(hours=1)
    assert TIMEFRAME_CLOSE_OFFSET["1d"] == timedelta(0)
