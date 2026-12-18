from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.market_data.repositories.candles import CandleRepository
from app.market_data.schemas.candle import NormalizedCandle
from app.market_data.services.normalization import ensure_utc, to_ist
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle

TargetTimeframe = Literal["15m", "1h"]

EXPECTED_BARS = {
    "15m": 3,
    "1h": 12,
}
SESSION_END_1H_BARS = 3  # 15:15-15:30 IST final 15-min window of NSE session


def _bucket_start_ist(ts_utc: datetime, target_tf: TargetTimeframe) -> datetime:
    """Align bucket start to NSE 09:15 IST session open."""
    ist_dt = to_ist(ts_utc)
    session_open = ist_dt.replace(hour=9, minute=15, second=0, microsecond=0)
    minutes_since_open = int((ist_dt - session_open).total_seconds() // 60)
    step = 15 if target_tf == "15m" else 60
    bucket_min = 0 if minutes_since_open < 0 else (minutes_since_open // step) * step
    bucket_ist = session_open + timedelta(minutes=bucket_min)
    return ensure_utc(bucket_ist, source_tz="Asia/Kolkata")


def _is_session_end_1h_bucket(bucket_utc: datetime) -> bool:
    ist_dt = to_ist(bucket_utc)
    return ist_dt.hour == 15 and ist_dt.minute == 15


def aggregate_5m_candles(
    candles_5m: list[MarketCandle],
    symbol: str,
    target_tf: TargetTimeframe,
    exclude_incomplete: bool = True,
    include_session_end_partial_1h: bool = True,
) -> tuple[list[NormalizedCandle], int]:
    """Aggregate 5m candles into 15m or 1h bars aligned to NSE 09:15 IST."""
    if not candles_5m:
        return [], 0

    buckets: dict[datetime, list[MarketCandle]] = defaultdict(list)
    for row in sorted(candles_5m, key=lambda r: r.timestamp):
        ist_dt = to_ist(row.timestamp)
        if ist_dt.second != 0 or ist_dt.minute % 5 != 0:
            continue
        b_start = _bucket_start_ist(row.timestamp, target_tf)
        buckets[b_start].append(row)

    expected = EXPECTED_BARS[target_tf]
    aggregated: list[NormalizedCandle] = []
    incomplete_count = 0

    for b_start in sorted(buckets.keys()):
        bars = buckets[b_start]
        is_session_end_1h = (
            target_tf == "1h"
            and _is_session_end_1h_bucket(b_start)
            and len(bars) == SESSION_END_1H_BARS
        )
        is_complete = len(bars) == expected

        if not is_complete and not (is_session_end_1h and include_session_end_partial_1h):
            incomplete_count += 1
            if exclude_incomplete:
                continue

        last_oi = None
        for b in reversed(bars):
            if b.open_interest is not None:
                last_oi = b.open_interest
                break

        total_vol = sum(b.volume for b in bars)
        source_ver = (
            "agg_5m_to_1h_session_end"
            if is_session_end_1h
            else f"agg_5m_to_{target_tf}"
        )
        quality = "VALID" if (is_complete or is_session_end_1h) else "SUSPICIOUS"

        aggregated.append(
            NormalizedCandle(
                provider=bars[0].provider,
                symbol=symbol,
                timeframe=target_tf,
                timestamp=b_start,
                open=bars[0].open,
                high=max(b.high for b in bars),
                low=min(b.low for b in bars),
                close=bars[-1].close,
                volume=total_vol,
                open_interest=last_oi,
                source_version=source_ver,
                quality_status=quality,
                tradability_status="TRADED" if total_vol > 0 else "NO_TRADES",
            )
        )

    return aggregated, incomplete_count


def persist_aggregated_timeframe(
    db: Session,
    instrument_id: int,
    target_tf: TargetTimeframe,
    exclude_incomplete: bool = True,
) -> dict[str, int]:
    """Read 5m candles for an instrument, aggregate to 15m/1h, and upsert into market_candles."""
    inst = db.get(Instrument, instrument_id)
    if inst is None:
        raise ValueError(f"Instrument {instrument_id} not found.")

    rows_5m = list(
        db.execute(
            select(MarketCandle)
            .where(
                MarketCandle.instrument_id == instrument_id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
            )
            .order_by(MarketCandle.timestamp.asc())
        )
        .scalars()
        .all()
    )

    agg_candles, incomplete_skipped = aggregate_5m_candles(
        candles_5m=rows_5m,
        symbol=inst.symbol,
        target_tf=target_tf,
        exclude_incomplete=exclude_incomplete,
    )
    repo = CandleRepository(db)
    inserted, updated = repo.upsert_candles(instrument_id=instrument_id, candles=agg_candles)
    db.commit()

    return {
        "source_5m_count": len(rows_5m),
        "aggregated_count": len(agg_candles),
        "incomplete_buckets": incomplete_skipped,
        "inserted": inserted,
        "updated": updated,
    }
