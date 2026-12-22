from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.services.ml.inference import build_latest_point_in_time_feature_vector

ONLINE_FEATURE_SOURCE_IDENTITY = "ONLINE_LIVE_FEATURES_V1"


def compute_incremental_live_features(
    db: Session,
    *,
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: str = "5m",
    horizon_minutes: int = 15,
    max_staleness_seconds: float = 900.0,
) -> dict[str, Any]:
    """
    Reconstruct causal point-in-time live features from completed candles.
    Isolates live dataset identity from historical development datasets and
    fails closed when upstream data is missing or stale.
    """
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        return {"status": "UNAVAILABLE", "reason": "INSTRUMENT_NOT_FOUND", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY}

    latest_candle = db.execute(
        select(MarketCandle)
        .where(
            MarketCandle.instrument_id == inst.id,
            MarketCandle.timeframe == timeframe,
            MarketCandle.quality_status == "VALID",
        )
        .order_by(MarketCandle.timestamp.desc())
        .limit(1)
    ).scalar_one_or_none()
    if latest_candle is None:
        return {"status": "UNAVAILABLE", "reason": "NO_COMPLETED_CANDLES", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY}

    decision_ts, available_at, vec = build_latest_point_in_time_feature_vector(db, horizon_minutes=horizon_minutes)
    if decision_ts is None or available_at is None or vec is None:
        return {
            "status": "FAILED_CLOSED",
            "reason": "INCOMPLETE_UPSTREAM_FEATURES",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
        }

    now = datetime.now(timezone.utc)
    avail = available_at if available_at.tzinfo else available_at.replace(tzinfo=timezone.utc)
    age_sec = (now - avail).total_seconds()
    if age_sec > max_staleness_seconds:
        return {
            "status": "STALE",
            "reason": f"FEATURES_STALE_{int(age_sec)}S",
            "decision_timestamp": decision_ts.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
        }

    return {
        "status": "READY",
        "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
        "decision_timestamp": decision_ts.isoformat(),
        "available_at": avail.isoformat(),
        "feature_count": len(vec),
    }


__all__ = ["ONLINE_FEATURE_SOURCE_IDENTITY", "compute_incremental_live_features"]
