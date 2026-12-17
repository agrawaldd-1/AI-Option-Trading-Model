from typing import Any

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle


def build_coverage_report(db: Session) -> dict[str, Any]:
    """Generate machine-readable market-data coverage statistics from PostgreSQL."""
    total_instruments = db.execute(select(func.count(Instrument.id))).scalar_one()
    ce_contracts = db.execute(
        select(func.count(Instrument.id)).where(Instrument.option_type == "CE")
    ).scalar_one()
    pe_contracts = db.execute(
        select(func.count(Instrument.id)).where(Instrument.option_type == "PE")
    ).scalar_one()
    unique_expiries = db.execute(
        select(func.count(distinct(Instrument.expiry_date))).where(
            Instrument.expiry_date.is_not(None)
        )
    ).scalar_one()
    unique_strikes = db.execute(
        select(func.count(distinct(Instrument.strike_price))).where(
            Instrument.strike_price.is_not(None)
        )
    ).scalar_one()

    candle_stats = db.execute(
        select(
            func.count(MarketCandle.id),
            func.min(MarketCandle.timestamp),
            func.max(MarketCandle.timestamp),
            func.sum(case((MarketCandle.volume == 0, 1), else_=0)),
            func.sum(case((MarketCandle.open_interest.is_(None), 1), else_=0)),
            func.sum(case((MarketCandle.implied_volatility.is_(None), 1), else_=0)),
            func.sum(case((MarketCandle.delta.is_(None), 1), else_=0)),
        )
    ).one()

    total_candles = candle_stats[0] or 0
    earliest_ts = candle_stats[1].isoformat() if candle_stats[1] else None
    latest_ts = candle_stats[2].isoformat() if candle_stats[2] else None
    zero_vol = int(candle_stats[3] or 0)
    missing_oi = int(candle_stats[4] or 0)
    missing_iv = int(candle_stats[5] or 0)
    missing_delta = int(candle_stats[6] or 0)

    by_timeframe_rows = db.execute(
        select(
            MarketCandle.timeframe,
            MarketCandle.provider,
            func.count(MarketCandle.id),
        ).group_by(MarketCandle.timeframe, MarketCandle.provider)
    ).all()

    by_timeframe = [
        {"timeframe": row[0], "provider": row[1], "candle_count": row[2]}
        for row in by_timeframe_rows
    ]

    def _pct(part: int, whole: int) -> float:
        return round((part / whole) * 100.0, 2) if whole > 0 else 0.0

    return {
        "summary": {
            "earliest_timestamp": earliest_ts,
            "latest_timestamp": latest_ts,
            "total_instruments": total_instruments,
            "ce_contracts": ce_contracts,
            "pe_contracts": pe_contracts,
            "unique_expiries": unique_expiries,
            "unique_strikes": unique_strikes,
            "total_candles": total_candles,
            "zero_volume_pct": _pct(zero_vol, total_candles),
            "missing_oi_pct": _pct(missing_oi, total_candles),
            "missing_iv_pct": _pct(missing_iv, total_candles),
            "missing_greeks_pct": _pct(missing_delta, total_candles),
        },
        "by_timeframe_provider": by_timeframe,
    }
