from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.market_data.services.normalization import ensure_utc, to_ist
from app.market_data.services.trading_calendar import find_missing_trading_sessions
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.phase3_data import DatasetInventory, QuarantinedRecord


def run_full_quality_audit(db: Session) -> dict[str, Any]:
    """Run all 8 Phase 3 dataset quality verification checks against PostgreSQL."""
    total_candles = db.execute(select(func.count(MarketCandle.id))).scalar_one()
    total_instruments = db.execute(select(func.count(Instrument.id))).scalar_one()
    quarantined_count = db.execute(select(func.count(QuarantinedRecord.id))).scalar_one()

    # 1. Duplicate check (should be 0 due to unique constraint)
    dup_count = db.execute(
        text(
            "SELECT count(*) FROM ("
            "  SELECT instrument_id, timeframe, timestamp, provider, count(*) AS c "
            "  FROM market_candles GROUP BY 1,2,3,4 HAVING count(*) > 1"
            ") t"
        )
    ).scalar_one()

    # 2. Invalid OHLC check (excluding valid EOD zero-volume settlement rows)
    invalid_ohlc_count = db.execute(
        text(
            "SELECT count(*) FROM market_candles "
            "WHERE NOT (volume = 0 AND open = 0 AND high = 0 AND low = 0 AND close >= 0 AND tradability_status = 'NO_TRADES') "
            "AND (high < low OR high < open OR high < close OR low > open OR low > close OR open <= 0 OR close < 0)"
        )
    ).scalar_one()

    # 3. Negative volume or invalid OI
    invalid_vol_oi = db.execute(
        text("SELECT count(*) FROM market_candles WHERE volume < 0 OR open_interest < 0")
    ).scalar_one()

    # 4. Zero-volume options records
    zero_vol_options = db.execute(
        text(
            "SELECT count(*) FROM market_candles mc "
            "JOIN instruments i ON i.id = mc.instrument_id "
            "WHERE i.instrument_type = 'OPTION' AND mc.volume = 0"
        )
    ).scalar_one()

    # 5. Expiry & strike validation
    invalid_contracts = db.execute(
        text(
            "SELECT count(*) FROM instruments "
            "WHERE instrument_type = 'OPTION' "
            "AND (option_type NOT IN ('CE', 'PE') OR strike_price <= 0 OR expiry_date IS NULL)"
        )
    ).scalar_one()

    # 6. Timestamp alignment check (all 5m bars must align to 5-min boundary, 0 seconds)
    unaligned_5m_count = db.execute(
        text(
            "SELECT count(*) FROM market_candles "
            "WHERE timeframe = '5m' AND (EXTRACT(SECOND FROM timestamp) != 0 OR (EXTRACT(MINUTE FROM timestamp)::int % 5) != 0)"
        )
    ).scalar_one()

    min_max_ts = db.execute(
        select(func.min(MarketCandle.timestamp), func.max(MarketCandle.timestamp))
    ).one()

    # 7. Coverage by timeframe & provider
    coverage_rows = db.execute(
        select(
            MarketCandle.timeframe,
            MarketCandle.provider,
            func.count(MarketCandle.id),
        ).group_by(MarketCandle.timeframe, MarketCandle.provider)
    ).all()

    # 8. Missing trading sessions for primary NIFTY 50 Index (1d & 5m) if present
    nifty_inst = db.execute(
        select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)
    ).scalar_one_or_none()

    session_audit: dict[str, Any] = {}
    if nifty_inst is not None:
        for tf in ("1d", "5m", "15m", "1h"):
            bounds = db.execute(
                select(func.min(MarketCandle.timestamp), func.max(MarketCandle.timestamp)).where(
                    MarketCandle.instrument_id == nifty_inst.id,
                    MarketCandle.timeframe == tf,
                )
            ).one()
            if bounds[0] and bounds[1]:
                sess = find_missing_trading_sessions(
                    db=db,
                    instrument_id=nifty_inst.id,
                    timeframe=tf,
                    start_date=bounds[0].date(),
                    end_date=bounds[1].date(),
                )
                if tf == "5m":
                    ts_rows = db.execute(
                        select(MarketCandle.timestamp).where(
                            MarketCandle.instrument_id == nifty_inst.id,
                            MarketCandle.timeframe == "5m",
                            MarketCandle.quality_status == "VALID",
                        )
                    ).scalars().all()
                    actual_set = set(ts_rows)
                    session_dates = sorted({to_ist(t).date() for t in actual_set})
                    expected_set: set[datetime] = set()
                    for d in session_dates:
                        day_start = datetime(d.year, d.month, d.day, 9, 15)
                        for b in range(75):
                            expected_set.add(ensure_utc(day_start + timedelta(minutes=5 * b), "Asia/Kolkata"))
                    missing_ts = sorted(expected_set - actual_set)
                    extra_ts = sorted(actual_set - expected_set)
                    sess["actual_5m_bars"] = len(actual_set)
                    sess["expected_5m_bars"] = len(expected_set)
                    sess["missing_5m_bars_count"] = len(missing_ts)
                    sess["extra_out_of_session_5m_count"] = len(extra_ts)
                    sess["sample_missing_5m_timestamps"] = [t.isoformat() for t in missing_ts[:10]]
                session_audit[tf] = sess

    inv_files = db.execute(select(func.count(DatasetInventory.id))).scalar_one()

    return {
        "audited_at": datetime.now(timezone.utc).isoformat(),
        "inventory_files_audited": inv_files,
        "total_instruments": total_instruments,
        "total_candles": total_candles,
        "quarantined_records": quarantined_count,
        "checks": {
            "duplicate_groups": int(dup_count),
            "invalid_ohlc_count": int(invalid_ohlc_count),
            "invalid_volume_or_oi_count": int(invalid_vol_oi),
            "zero_volume_options_preserved": int(zero_vol_options),
            "invalid_option_contracts": int(invalid_contracts),
            "unaligned_5m_timestamps": int(unaligned_5m_count),
            "earliest_timestamp": min_max_ts[0].isoformat() if min_max_ts[0] else None,
            "latest_timestamp": min_max_ts[1].isoformat() if min_max_ts[1] else None,
        },
        "coverage_by_timeframe_provider": [
            {"timeframe": r[0], "provider": r[1], "count": int(r[2])} for r in coverage_rows
        ],
        "nifty_session_completeness": session_audit,
    }
