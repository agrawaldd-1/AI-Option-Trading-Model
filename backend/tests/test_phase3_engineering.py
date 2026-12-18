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
    from sqlalchemy import delete
    from app.market_data.services.data_access import HistoricalDataAccessService, TIMEFRAME_CLOSE_OFFSET
    from app.models.instrument import Instrument

    assert TIMEFRAME_CLOSE_OFFSET["5m"] == timedelta(minutes=5)
    assert TIMEFRAME_CLOSE_OFFSET["15m"] == timedelta(minutes=15)
    assert TIMEFRAME_CLOSE_OFFSET["1h"] == timedelta(hours=1)
    assert TIMEFRAME_CLOSE_OFFSET["1d"] == timedelta(0)


def test_eod_options_publication_delay_availability() -> None:
    from sqlalchemy import delete
    from app.market_data.services.data_access import HistoricalDataAccessService
    from app.models.instrument import Instrument

    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.close()
        pytest.skip("PostgreSQL not reachable")

    inst = None
    try:
        inst = Instrument(
            provider="nse_bhavcopy",
            provider_instrument_id="EOD_PUB_TEST_CE",
            exchange="NSE",
            underlying="NIFTY",
            symbol="EOD_PUB_TEST_CE",
            instrument_type="OPTION",
            option_type="CE",
            strike_price=Decimal("24000"),
            expiry_date=date(2025, 11, 27),
        )
        db.add(inst)
        db.flush()
        db.add(
            MarketCandle(
                instrument_id=inst.id,
                timeframe="1d",
                timestamp=ensure_utc(datetime(2025, 11, 27, 15, 30), "Asia/Kolkata"),
                open=Decimal("100"),
                high=Decimal("120"),
                low=Decimal("90"),
                close=Decimal("110"),
                settlement_price=Decimal("112"),
                volume=100,
                provider="nse_bhavcopy",
                source_version="test",
                quality_status="VALID",
                tradability_status="TRADED",
            )
        )
        db.commit()

        dal = HistoricalDataAccessService(db)
        # 17:55 IST -> before 18:00 IST assumed Bhavcopy publication -> must NOT be returned
        assert (
            len(
                dal.get_options_by_expiry_and_strike(
                    underlying="NIFTY",
                    expiry_date=date(2025, 11, 27),
                    strike_price=24000.0,
                    option_type="CE",
                    as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 17, 55), "Asia/Kolkata"),
                )
            )
            == 0
        )
        # 18:00 IST -> published -> MUST be returned
        assert (
            len(
                dal.get_options_by_expiry_and_strike(
                    underlying="NIFTY",
                    expiry_date=date(2025, 11, 27),
                    strike_price=24000.0,
                    option_type="CE",
                    as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 18, 0), "Asia/Kolkata"),
                )
            )
            == 1
        )
    finally:
        if inst and inst.id:
            db.execute(delete(MarketCandle).where(MarketCandle.instrument_id == inst.id))
            db.execute(delete(Instrument).where(Instrument.id == inst.id))
            db.commit()
        db.close()

    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.close()
        pytest.skip("PostgreSQL not reachable")

    inst = None
    try:
        inst = Instrument(
            provider="test_pit",
            provider_instrument_id="PIT_TEST_INST",
            exchange="NSE",
            underlying="NIFTY",
            symbol="PIT_TEST_INST",
            instrument_type="INDEX",
        )
        db.add(inst)
        db.flush()

        # 15m bar starting 09:15 IST (closes 09:30 IST) + session-end 1h bar starting 15:15 IST (closes 15:30 IST) + 1d EOD at 15:30 IST
        db.add_all([
            MarketCandle(
                instrument_id=inst.id, timeframe="15m",
                timestamp=ensure_utc(datetime(2025, 11, 27, 9, 15), "Asia/Kolkata"),
                open=Decimal("100"), high=Decimal("105"), low=Decimal("99"), close=Decimal("102"),
                volume=0, provider="test_pit", source_version="v1", quality_status="VALID",
            ),
            MarketCandle(
                instrument_id=inst.id, timeframe="1h",
                timestamp=ensure_utc(datetime(2025, 11, 27, 15, 15), "Asia/Kolkata"),
                open=Decimal("100"), high=Decimal("105"), low=Decimal("99"), close=Decimal("102"),
                volume=0, provider="test_pit", source_version="agg_5m_to_1h_session_end", quality_status="VALID",
            ),
            MarketCandle(
                instrument_id=inst.id, timeframe="1d",
                timestamp=ensure_utc(datetime(2025, 11, 27, 15, 30), "Asia/Kolkata"),
                open=Decimal("100"), high=Decimal("105"), low=Decimal("99"), close=Decimal("102"),
                volume=0, provider="test_pit", source_version="v1", quality_status="VALID",
            ),
        ])
        db.commit()

        dal = HistoricalDataAccessService(db)
        # 09:20 IST -> 09:15 15m bar is still forming -> must NOT be returned
        assert len(dal.get_candles(inst.id, "15m", as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 9, 20), "Asia/Kolkata"))) == 0
        # 09:30 IST -> 09:15 15m bar is closed -> MUST be returned
        assert len(dal.get_candles(inst.id, "15m", as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 9, 30), "Asia/Kolkata"))) == 1
        # 15:25 IST -> session-end 1h bar (15:15-15:30) and 1d EOD (15:30) must NOT be returned
        assert len(dal.get_candles(inst.id, "1h", as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 15, 25), "Asia/Kolkata"))) == 0
        assert len(dal.get_candles(inst.id, "1d", as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 15, 25), "Asia/Kolkata"))) == 0
        # 15:30 IST -> BOTH session-end 1h bar and 1d EOD MUST be returned
        assert len(dal.get_candles(inst.id, "1h", as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 15, 30), "Asia/Kolkata"))) == 1
        assert len(dal.get_candles(inst.id, "1d", as_of_timestamp=ensure_utc(datetime(2025, 11, 27, 15, 30), "Asia/Kolkata"))) == 1
    finally:
        if inst and inst.id:
            db.execute(delete(MarketCandle).where(MarketCandle.instrument_id == inst.id))
            db.execute(delete(Instrument).where(Instrument.id == inst.id))
            db.commit()
        db.close()


def test_session_end_partial_1h_candle_is_preserved_as_valid() -> None:
    base_ist = datetime(2025, 11, 27, 15, 15)
    bars = [
        MarketCandle(
            instrument_id=1,
            timestamp=ensure_utc(base_ist + timedelta(minutes=5 * idx), "Asia/Kolkata"),
            timeframe="5m",
            open=Decimal("100"),
            high=Decimal("105"),
            low=Decimal("99"),
            close=Decimal("102"),
            volume=100,
            provider="local_parquet",
        )
        for idx in range(3)
    ]
    agg, incomplete = aggregate_5m_candles(
        candles_5m=bars,
        symbol="NSE:NIFTY50-INDEX",
        target_tf="1h",
        exclude_incomplete=True,
        include_session_end_partial_1h=True,
    )
    assert incomplete == 0
    assert len(agg) == 1
    assert agg[0].source_version == "agg_5m_to_1h_session_end"
    assert agg[0].quality_status == "VALID"


def test_malformed_csv_row_is_quarantined_and_missing_oi_preserved(tmp_path) -> None:
    from pathlib import Path
    from sqlalchemy import delete
    from app.market_data.services.bulk_ingestion import run_resumable_options_csv_import
    from app.models.instrument import Instrument
    from app.models.phase3_data import IngestionCheckpoint, QuarantinedRecord

    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.close()
        pytest.skip("PostgreSQL not reachable")

    csv_file = Path(tmp_path) / "test_opts.csv"
    csv_file.write_text(
        "trade_date,symbol,expiry_date,strike_price,option_type,open,high,low,close,settle_price,volume_qty,open_interest,chg_in_oi\n"
        "2025-11-27,NIFTY_TEST_Q,2025-11-27,24000,CE,10.0,12.0,9.0,11.0,11.5,100,,0\n"
        "BAD_DATE,NIFTY_TEST_Q,2025-11-27,24000,CE,10.0,12.0,9.0,11.0,11.5,100,500,0\n",
        encoding="utf-8",
    )

    ckpt = None
    try:
        ckpt = run_resumable_options_csv_import(db, csv_file, chunk_size=10)
        assert ckpt.status == "COMPLETED"
        assert ckpt.inserted_rows == 1
        assert ckpt.rejected_rows == 1

        q_row = db.query(QuarantinedRecord).filter(QuarantinedRecord.batch_id == ckpt.batch_id).first()
        assert q_row is not None
        assert q_row.reason == "malformed_csv_row"

        inst = db.query(Instrument).filter(Instrument.underlying == "NIFTY_TEST_Q").first()
        assert inst is not None
        candle = db.query(MarketCandle).filter(MarketCandle.instrument_id == inst.id).first()
        assert candle is not None
        assert candle.open_interest is None
        assert candle.close == Decimal("11.000000")
        assert candle.settlement_price == Decimal("11.500000")
    finally:
        if ckpt:
            db.execute(delete(QuarantinedRecord).where(QuarantinedRecord.batch_id == ckpt.batch_id))
            db.execute(delete(IngestionCheckpoint).where(IngestionCheckpoint.batch_id == ckpt.batch_id))
        inst_rows = db.query(Instrument).filter(Instrument.underlying == "NIFTY_TEST_Q").all()
        for ir in inst_rows:
            db.execute(delete(MarketCandle).where(MarketCandle.instrument_id == ir.id))
            db.execute(delete(Instrument).where(Instrument.id == ir.id))
        db.commit()
        db.close()
