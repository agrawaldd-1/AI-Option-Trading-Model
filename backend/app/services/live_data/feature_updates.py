import json
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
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
from app.services.ml.feature_registry import build_feature_registry
from app.services.ml.frozen_policy import load_frozen_research_policy
from app.services.ml.point_in_time import assemble_point_in_time_dataset

ONLINE_FEATURE_SOURCE_IDENTITY = "ONLINE_LIVE_FEATURES_V1"


def _load_canonical_99_feature_order() -> list[str]:
    try:
        policy = load_frozen_research_policy()
        schema_path = Path(policy["primary_candidate"]["feature_schema_path"])
        if schema_path.exists():
            raw = json.loads(schema_path.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                if isinstance(raw[0], dict) and "feature_name" in raw[0]:
                    return [str(x["feature_name"]) for x in raw]
                return [str(x) for x in raw]
    except Exception:
        pass
    cfg = load_ml_config()
    reg = build_feature_registry(
        include_derivatives=False,
        include_directional=False,
        schema_version=cfg.feature_schema_version,
    )
    return [f.feature_name for f in reg]


def _compute_causal_live_indicators(
    closes: list[float], highs: list[float], lows: list[float]
) -> dict[str, float | None]:
    """Compute causal EMA21 (true span=21), RSI14, and ATR14 from completed candles."""
    if not closes:
        return {"ema_21": None, "rsi_14": None, "atr_14": None}
    s_close = pd.Series(closes, dtype=float)
    ema_21 = float(s_close.ewm(span=21, adjust=False).mean().iloc[-1]) if len(closes) >= 21 else None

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
    if len(closes) >= 15:
        tr_vals: list[float] = []
        for i in range(1, len(closes)):
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
            tr_vals.append(tr)
        atr_14 = float(pd.Series(tr_vals, dtype=float).ewm(alpha=1.0 / 14.0, adjust=False).mean().iloc[-1])

    return {"ema_21": ema_21, "rsi_14": rsi_14, "atr_14": atr_14}


def compute_incremental_live_features(
    db: Session,
    *,
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: str = "5m",
    horizon_minutes: int = 15,
    max_staleness_seconds: float = 900.0,
    candle_timestamp: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    bypass_safety_gate_for_test: bool = False,
    precomputed_pit_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """
    Assemble all 99 canonical causal features in the exact trained order using
    the shared `assemble_point_in_time_dataset` path (`dataset_v1.1.1_15m_spot_directional_737715a001`).
    Never fabricates missing values or uses future labels.
    """
    if not bypass_safety_gate_for_test and not get_settings().LIVE_PIPELINE_INFERENCE_ENABLED:
        return {
            "status": "DISABLED_BY_SAFETY_LOCK",
            "reason": "LIVE_PIPELINE_INFERENCE_ENABLED is false until causal parity is verified.",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    eval_time = as_of_timestamp or datetime.now(timezone.utc)
    if eval_time.tzinfo is None:
        eval_time = eval_time.replace(tzinfo=timezone.utc)

    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "INSTRUMENT_NOT_FOUND",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    q = select(MarketCandle).where(
        MarketCandle.instrument_id == inst.id,
        MarketCandle.timeframe == timeframe,
        MarketCandle.quality_status == "VALID",
    )
    if candle_timestamp is not None:
        ts_c = candle_timestamp if candle_timestamp.tzinfo else candle_timestamp.replace(tzinfo=timezone.utc)
        q = q.where(MarketCandle.timestamp == ts_c)
    else:
        q = q.where(MarketCandle.timestamp <= eval_time - timedelta(minutes=5))

    latest = db.execute(q.order_by(MarketCandle.timestamp.desc()).limit(1)).scalar_one_or_none()
    if latest is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "NO_COMPLETED_CANDLES",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    avail = latest.available_at or (latest.timestamp + timedelta(minutes=5))
    if avail.tzinfo is None:
        avail = avail.replace(tzinfo=timezone.utc)
    if avail > eval_time:
        return {
            "status": "FAILED_CLOSED",
            "reason": "CANDLE_FUTURE_AVAILABLE",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    age_sec = (eval_time - avail).total_seconds()
    if age_sec > max_staleness_seconds:
        return {
            "status": "STALE",
            "reason": f"FEATURES_STALE_{int(age_sec)}S",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    # Persist isolated live MarketFeature provenance with true EMA21
    warmup_desc = list(
        db.execute(
            select(MarketCandle)
            .where(
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == timeframe,
                MarketCandle.quality_status == "VALID",
                MarketCandle.timestamp <= latest.timestamp,
            )
            .order_by(MarketCandle.timestamp.desc())
            .limit(60)
        )
        .scalars()
        .all()
    )
    ordered_warm = list(reversed(warmup_desc))
    ind = _compute_causal_live_indicators(
        [float(c.close) for c in ordered_warm],
        [float(c.high) for c in ordered_warm],
        [float(c.low) for c in ordered_warm],
    )
    stmt = (
        pg_insert(MarketFeature)
        .values(
            instrument_id=inst.id,
            timeframe=timeframe,
            timestamp=latest.timestamp,
            candle_close_time=latest.timestamp + timedelta(minutes=5),
            available_at=avail,
            feature_version=ONLINE_FEATURE_SOURCE_IDENTITY,
            source_dataset_version=ONLINE_FEATURE_SOURCE_IDENTITY,
            quality_status="VALID",
            ema_21=Decimal(str(round(ind["ema_21"], 6))) if ind["ema_21"] is not None else None,
            rsi_14=Decimal(str(round(ind["rsi_14"], 6))) if ind["rsi_14"] is not None else None,
            atr_14=Decimal(str(round(ind["atr_14"], 6))) if ind["atr_14"] is not None else None,
            features_json={
                "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
                **{k: v for k, v in ind.items() if v is not None},
            },
            unavailable_features=[k for k, v in ind.items() if v is None],
        )
        .on_conflict_do_nothing(constraint="uq_market_features_inst_tf_ts_ver")
    )
    db.execute(stmt)
    db.commit()

    # Assemble exact 99 canonical features via shared point-in-time dataset assembler (no future labels)
    if precomputed_pit_df is not None:
        df = precomputed_pit_df[precomputed_pit_df["decision_timestamp"] == latest.timestamp]
        meta = {"source": "precomputed_pit_df"}
    else:
        cfg = load_ml_config()
        horizon = next((h for h in cfg.forecast_horizons if h.name == f"{horizon_minutes}m"), cfg.forecast_horizons[0])
        df, meta = assemble_point_in_time_dataset(
            db=db,
            config=cfg,
            research_profile="SPOT_RESEARCH_BASELINE",
            horizon=horizon,
            target_timestamps={latest.timestamp},
        )
    if df.empty:
        return {
            "status": "FAILED_CLOSED",
            "reason": "INCOMPLETE_CANONICAL_99_FEATURES",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
            "assembler_meta": meta,
        }

    row = df.iloc[-1]
    canonical_order = _load_canonical_99_feature_order()
    missing_cols = [c for c in canonical_order if c not in df.columns]
    if missing_cols or len(canonical_order) != 99:
        return {
            "status": "FAILED_CLOSED",
            "reason": f"FEATURE_SCHEMA_MISMATCH:{len(canonical_order)}:{len(missing_cols)}",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    max_src = row.get("max_source_available_at")
    max_src_iso = None
    if pd.notna(max_src):
        max_src_dt = pd.Timestamp(max_src).to_pydatetime()
        if max_src_dt.tzinfo is None:
            max_src_dt = max_src_dt.replace(tzinfo=timezone.utc)
        max_src_iso = max_src_dt.isoformat()
        if max_src_dt > eval_time or max_src_dt > avail:
            return {
                "status": "FAILED_CLOSED",
                "reason": "MAX_SOURCE_AVAILABILITY_VIOLATION",
                "decision_timestamp": latest.timestamp.isoformat(),
                "available_at": avail.isoformat(),
                "max_source_available_at": max_src_iso,
                "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
                "feature_count": 0,
            }

    cfg = load_ml_config()
    reg = build_feature_registry(
        include_derivatives=False,
        include_directional=False,
        schema_version=cfg.feature_schema_version,
    )
    required_set = {f.feature_name for f in reg if f.required}

    vec: dict[str, float | None] = {}
    missing_required: list[str] = []
    non_finite_optional: list[str] = []
    for col in canonical_order:
        val = row[col]
        if pd.isna(val):
            if col in required_set:
                missing_required.append(col)
            else:
                vec[col] = None
            continue
        fval = float(val)
        if not math.isfinite(fval):
            if col in required_set:
                missing_required.append(col)
            else:
                non_finite_optional.append(col)
                vec[col] = None
            continue
        vec[col] = fval

    if missing_required:
        return {
            "status": "FAILED_CLOSED",
            "reason": f"MISSING_OR_NON_FINITE_REQUIRED_FEATURES:{len(missing_required)}",
            "missing_features": missing_required[:10],
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": len([v for v in vec.values() if v is not None]),
        }

    return {
        "status": "READY",
        "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
        "decision_timestamp": latest.timestamp.isoformat(),
        "available_at": avail.isoformat(),
        "max_source_available_at": max_src_iso,
        "feature_count": len(vec),
        "feature_order": canonical_order,
        "feature_vector": vec,
        "indicators": ind,
    }


__all__ = ["ONLINE_FEATURE_SOURCE_IDENTITY", "compute_incremental_live_features"]
