from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.services.ml.configuration import load_ml_config
from app.services.ml.point_in_time import assemble_point_in_time_dataset

ONLINE_FEATURE_SOURCE_IDENTITY = "ONLINE_LIVE_FEATURES_V1"


def _compute_causal_live_indicators(closes: list[float], highs: list[float], lows: list[float]) -> dict[str, float | None]:
    if not closes:
        return {"ema_20": None, "rsi_14": None, "atr_14": None}
    s_close = pd.Series(closes, dtype=float)
    ema_20 = float(s_close.ewm(span=20, adjust=False).mean().iloc[-1]) if len(closes) >= 1 else None

    rsi_14: float | None = None
    if len(closes) >= 15:
        delta = s_close.diff()
        gain = delta.clip(lower=0.0).ewm(alpha=1.0 / 14.0, adjust=False).mean()
        loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / 14.0, adjust=False).mean()
        last_loss = float(loss.iloc[-1])
        last_gain = float(gain.iloc[-1])
        if last_loss == 0.0:
            rsi_14 = 100.0 if last_gain > 0 else 50.0
        else:
            rs = last_gain / last_loss
            rsi_14 = float(100.0 - (100.0 / (1.0 + rs)))

    atr_14: float | None = None
    if len(closes) >= 2:
        tr_vals: list[float] = []
        for i in range(1, len(closes)):
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
            tr_vals.append(tr)
        atr_14 = float(pd.Series(tr_vals, dtype=float).ewm(alpha=1.0 / 14.0, adjust=False).mean().iloc[-1])

    return {"ema_20": ema_20, "rsi_14": rsi_14, "atr_14": atr_14}


def compute_incremental_live_features(
    db: Session,
    *,
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: str = "5m",
    horizon_minutes: int = 15,
    max_staleness_seconds: float = 900.0,
    candle_timestamp: datetime | None = None,
    bypass_safety_gate_for_test: bool = False,
) -> dict[str, Any]:
    """
    Compute and persist causal incremental live features for a completed candle
    using an isolated feature_version (`ONLINE_LIVE_FEATURES_V1`).
    Remains disabled unless LIVE_PIPELINE_INFERENCE_ENABLED=true.
    """
    if not bypass_safety_gate_for_test and not get_settings().LIVE_PIPELINE_INFERENCE_ENABLED:
        return {
            "status": "DISABLED_BY_SAFETY_LOCK",
            "reason": "LIVE_PIPELINE_INFERENCE_ENABLED is false until causal parity is verified.",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
        }
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        return {"status": "UNAVAILABLE", "reason": "INSTRUMENT_NOT_FOUND", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY}

    q = select(MarketCandle).where(
        MarketCandle.instrument_id == inst.id,
        MarketCandle.timeframe == timeframe,
        MarketCandle.quality_status == "VALID",
    )
    if candle_timestamp is not None:
        q = q.where(MarketCandle.timestamp <= candle_timestamp)
    recent_desc = list(db.execute(q.order_by(MarketCandle.timestamp.desc()).limit(60)).scalars().all())
    if not recent_desc:
        return {"status": "UNAVAILABLE", "reason": "NO_COMPLETED_CANDLES", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY}

    latest = recent_desc[0]
    ordered = list(reversed(recent_desc))
    ind = _compute_causal_live_indicators(
        [float(c.close) for c in ordered],
        [float(c.high) for c in ordered],
        [float(c.low) for c in ordered],
    )

    avail = latest.available_at or (latest.timestamp + timedelta(minutes=5))
    if avail.tzinfo is None:
        avail = avail.replace(tzinfo=timezone.utc)

    # Persist isolated live MarketFeature row
    candle_close = latest.timestamp + timedelta(minutes=5)
    stmt = (
        pg_insert(MarketFeature)
        .values(
            instrument_id=inst.id,
            timeframe=timeframe,
            timestamp=latest.timestamp,
            candle_close_time=candle_close,
            available_at=avail,
            feature_version=ONLINE_FEATURE_SOURCE_IDENTITY,
            source_dataset_version=ONLINE_FEATURE_SOURCE_IDENTITY,
            quality_status="VALID",
            ema_21=Decimal(str(round(ind["ema_20"], 6))) if ind["ema_20"] is not None else None,
            rsi_14=Decimal(str(round(ind["rsi_14"], 6))) if ind["rsi_14"] is not None else None,
            atr_14=Decimal(str(round(ind["atr_14"], 6))) if ind["atr_14"] is not None else None,
            features_json={"dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY, **{k: v for k, v in ind.items() if v is not None}},
            unavailable_features=[k for k, v in ind.items() if v is None],
        )
        .on_conflict_do_nothing(constraint="uq_market_features_inst_tf_ts_ver")
    )
    db.execute(stmt)
    db.commit()

    # Reconstruct 99 canonical features via shared point-in-time assembler when available
    cfg = load_ml_config()
    horizon = next((h for h in cfg.forecast_horizons if h.name == f"{horizon_minutes}m"), cfg.forecast_horizons[0])
    df, _ = assemble_point_in_time_dataset(
        db=db,
        config=cfg,
        research_profile="SPOT_RESEARCH_BASELINE",
        horizon=horizon,
        target_timestamps={latest.timestamp},
    )
    canonical_count = 0
    if not df.empty:
        meta_cols = {"decision_timestamp", "available_at", "max_source_available_at", "session_date_ist", "spot_close"}
        canonical_count = len([c for c in df.columns if c not in meta_cols])

    now = datetime.now(timezone.utc)
    age_sec = (now - avail).total_seconds()
    if age_sec > max_staleness_seconds:
        return {
            "status": "STALE",
            "reason": f"FEATURES_STALE_{int(age_sec)}S",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "indicators": ind,
            "canonical_feature_count": canonical_count,
        }

    return {
        "status": "READY",
        "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
        "decision_timestamp": latest.timestamp.isoformat(),
        "available_at": avail.isoformat(),
        "indicators": ind,
        "feature_count": canonical_count,
    }


__all__ = ["ONLINE_FEATURE_SOURCE_IDENTITY", "compute_incremental_live_features"]
