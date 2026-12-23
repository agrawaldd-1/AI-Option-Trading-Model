from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.market_data.schemas.candle import SupportedTimeframe
from app.models.instrument import Instrument
from app.models.live_data import DataGapRecord
from app.models.market_candle import MarketCandle

IST = ZoneInfo("Asia/Kolkata")


def record_detected_gap(
    db: Session,
    *,
    instrument_symbol: str,
    timeframe: str,
    gap_start: datetime,
    gap_end: datetime,
) -> DataGapRecord:
    gap = DataGapRecord(
        instrument_symbol=instrument_symbol,
        timeframe=timeframe,
        gap_start=gap_start,
        gap_end=gap_end,
        recovered=False,
        status="DETECTED",
        detected_at=datetime.now(timezone.utc),
    )
    db.add(gap)
    db.commit()
    db.refresh(gap)
    return gap


def detect_and_record_gaps(
    db: Session,
    *,
    instrument_symbol: str,
    timeframe: str,
    timestamps: list[datetime],
    step_minutes: int = 5,
) -> list[DataGapRecord]:
    if len(timestamps) < 2:
        return []
    ordered = sorted(t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in timestamps)
    step = timedelta(minutes=step_minutes)
    created: list[DataGapRecord] = []
    for prev, cur in zip(ordered, ordered[1:]):
        if prev.astimezone(IST).date() != cur.astimezone(IST).date():
            continue
        if (cur - prev) > step:
            created.append(
                record_detected_gap(
                    db,
                    instrument_symbol=instrument_symbol,
                    timeframe=timeframe,
                    gap_start=prev + step,
                    gap_end=cur - step,
                )
            )
    return created


def recover_gaps_from_provider(
    db: Session,
    *,
    provider: Any,
) -> dict[str, int]:
    pending = list(
        db.execute(
            select(DataGapRecord).where(
                DataGapRecord.recovered.is_(False),
                DataGapRecord.status == "DETECTED",
            )
        )
        .scalars()
        .all()
    )
    recovered_count = 0
    unrecoverable_count = 0
    candles_persisted = 0

    for gap in pending:
        inst = db.execute(
            select(Instrument).where(Instrument.symbol == gap.instrument_symbol).limit(1)
        ).scalar_one_or_none()
        if inst is None:
            gap.status = "UNRECOVERABLE"
            gap.recovery_source = "UNKNOWN_INSTRUMENT"
            unrecoverable_count += 1
            continue

        start_d = gap.gap_start.astimezone(IST).date()
        end_d = gap.gap_end.astimezone(IST).date()
        tf: SupportedTimeframe = gap.timeframe  # type: ignore[assignment]
        res = provider.get_historical_candles(
            symbol=gap.instrument_symbol,
            timeframe=tf,
            start_date=start_d,
            end_date=end_d,
        )
        matched = [c for c in res.items if gap.gap_start <= c.timestamp <= gap.gap_end]
        for c in matched:
            stmt = (
                pg_insert(MarketCandle)
                .values(
                    instrument_id=inst.id,
                    timeframe=gap.timeframe,
                    timestamp=c.timestamp,
                    open=c.open,
                    high=c.high,
                    low=c.low,
                    close=c.close,
                    volume=c.volume,
                    open_interest=c.open_interest,
                    provider="fyers",
                    source_version="FYERS_GAP_RECOVERY_V3",
                    quality_status="VALID",
                )
                .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
                .returning(MarketCandle.id)
            )
            if db.execute(stmt).scalar_one_or_none() is not None:
                candles_persisted += 1

        if matched:
            gap.recovered = True
            gap.status = "RECOVERED"
            gap.recovery_source = "FYERS_REST_HISTORY"
            recovered_count += 1
        else:
            gap.recovered = False
            gap.status = "UNRECOVERABLE"
            gap.recovery_source = "UNRECOVERABLE_NO_DATA"
            unrecoverable_count += 1

    db.commit()
    return {
        "checked": len(pending),
        "recovered": recovered_count,
        "unrecoverable": unrecoverable_count,
        "candles_persisted": candles_persisted,
    }


def list_unrecovered_gaps(db: Session) -> list[dict[str, Any]]:
    rows = list(db.execute(select(DataGapRecord).where(DataGapRecord.recovered.is_(False))).scalars().all())
    return [
        {
            "id": int(r.id),
            "symbol": r.instrument_symbol,
            "timeframe": r.timeframe,
            "status": r.status,
            "gap_start": r.gap_start.isoformat(),
            "gap_end": r.gap_end.isoformat(),
            "recovery_source": r.recovery_source,
        }
        for r in rows
    ]


def get_gap_summary(db: Session) -> dict[str, int]:
    detected = int(
        db.execute(select(func.count(DataGapRecord.id)).where(DataGapRecord.status == "DETECTED")).scalar_one()
    )
    recovered = int(
        db.execute(select(func.count(DataGapRecord.id)).where(DataGapRecord.status == "RECOVERED")).scalar_one()
    )
    unrecoverable = int(
        db.execute(select(func.count(DataGapRecord.id)).where(DataGapRecord.status == "UNRECOVERABLE")).scalar_one()
    )
    return {
        "detected_pending": detected,
        "recovered": recovered,
        "unrecoverable": unrecoverable,
    }
