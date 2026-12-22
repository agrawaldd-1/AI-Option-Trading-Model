from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.live_data import DataGapRecord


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
        detected_at=datetime.now(timezone.utc),
    )
    db.add(gap)
    db.commit()
    db.refresh(gap)
    return gap


def list_unrecovered_gaps(db: Session) -> list[dict[str, Any]]:
    rows = list(db.execute(select(DataGapRecord).where(DataGapRecord.recovered.is_(False))).scalars().all())
    return [
        {
            "id": int(r.id),
            "symbol": r.instrument_symbol,
            "timeframe": r.timeframe,
            "gap_start": r.gap_start.isoformat(),
            "gap_end": r.gap_end.isoformat(),
        }
        for r in rows
    ]
