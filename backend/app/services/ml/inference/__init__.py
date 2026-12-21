import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.chart_patterns import ChartPatternLifecycleEvent, DetectedChartPattern
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot
from app.models.patterns import DetectedPattern
from app.models.phase9_intelligence import MarketContextSnapshot, VolatilitySnapshot
from app.models.setups import DetectedSetup
from app.services.ml.configuration import load_ml_config
from app.services.ml.features.patterns import extract_pattern_features
from app.services.ml.features.price import extract_price_features
from app.services.ml.features.session import extract_session_features
from app.services.ml.features.setups import extract_setup_features
from app.services.ml.features.structure import extract_structure_features
from app.services.ml.features.technical import extract_technical_features
from app.services.ml.features.volatility import extract_volatility_features
from app.services.ml.registry import (
    get_approved_research_model,
    load_portable_artifact,
    verify_model_artifact,
)
from app.services.patterns.geometry import IST, CandleBar


def validate_output_probabilities(
    p_up: float | None,
    p_down: float | None,
    p_side: float | None,
    tol: float = 1e-4,
) -> tuple[bool, str | None]:
    vals = (p_up, p_down, p_side)
    if any(v is None or not math.isfinite(v) for v in vals):
        return False, "NON_FINITE_OR_NULL_PROBABILITIES"
    if any(v < 0.0 or v > 1.0 for v in vals):  # type: ignore[operator]
        return False, "PROBABILITIES_OUT_OF_RANGE"
    if abs(sum(vals) - 1.0) > tol:  # type: ignore[arg-type]
        return False, "PROBABILITIES_DO_NOT_SUM_TO_ONE"
    return True, None


def validate_probability_array(
    probs: Any,
    *,
    estimator: Any = None,
    tol: float = 1e-4,
) -> tuple[bool, str | None]:
    arr = np.asarray(probs, dtype=float)
    if arr.ndim != 2 or arr.shape[0] != 1 or arr.shape[1] not in (2, 3):
        return False, f"INVALID_PROBABILITY_SHAPE:{arr.shape}"
    if not np.isfinite(arr).all():
        return False, "NON_FINITE_PROBABILITIES"
    if (arr < 0.0).any() or (arr > 1.0).any():
        return False, "PROBABILITIES_OUT_OF_RANGE"
    if abs(float(arr[0].sum()) - 1.0) > tol:
        return False, "PROBABILITIES_DO_NOT_SUM_TO_ONE"
    classes = getattr(estimator, "classes_", None)
    if classes is not None:
        cls_list = list(classes)
        if arr.shape[1] == 2 and cls_list != [0, 1]:
            return False, f"UNEXPECTED_BINARY_CLASS_ORDER:{cls_list}"
        if arr.shape[1] == 3 and cls_list != ["DOWN", "SIDEWAYS", "UP"]:
            return False, f"UNEXPECTED_MULTICLASS_ORDER:{cls_list}"
    return True, None


def build_latest_point_in_time_feature_vector(
    db: Session,
    *,
    horizon_minutes: int = 15,  # noqa: ARG001
) -> tuple[datetime | None, datetime | None, dict[str, Any] | None]:
    """Assemble genuine point-in-time feature vector for the latest valid NIFTY 5M bar."""
    cfg = load_ml_config()
    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    if inst is None:
        return None, None, None

    c_rows = list(
        db.execute(
            select(
                MarketCandle.timestamp,
                MarketCandle.open,
                MarketCandle.high,
                MarketCandle.low,
                MarketCandle.close,
                MarketCandle.volume,
                MarketCandle.quality_status,
                MarketCandle.source_version,
            )
            .where(
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
            )
            .order_by(MarketCandle.timestamp.desc())
            .limit(80)
        ).all()
    )
    if not c_rows:
        return None, None, None
    c_rows.reverse()
    bars = [
        CandleBar(
            timestamp=r[0],
            candle_close_time=r[0] + timedelta(minutes=5),
            open=float(r[1]),
            high=float(r[2]),
            low=float(r[3]),
            close=float(r[4]),
            volume=int(r[5]),
            quality_status=r[6],
            source_version=r[7],
        )
        for r in c_rows
    ]
    bar = bars[-1]
    as_of = bar.candle_close_time
    d_ist = bar.timestamp.astimezone(IST).date()

    sess_bars = [b for b in bars if b.timestamp.astimezone(IST).date() == d_ist]
    sess_open = sess_bars[0].open if sess_bars else bar.open
    sess_high = max(b.high for b in sess_bars) if sess_bars else bar.high
    sess_low = min(b.low for b in sess_bars) if sess_bars else bar.low
    prev_bars = [b for b in bars if b.timestamp.astimezone(IST).date() < d_ist]
    gap_pct = ((sess_open - prev_bars[-1].close) / prev_bars[-1].close) if prev_bars and prev_bars[-1].close > 0 else 0.0

    def _latest_feat(tf: str):
        row = db.execute(
            select(MarketFeature.available_at, MarketFeature.features_json)
            .where(
                MarketFeature.instrument_id == inst.id,
                MarketFeature.timeframe == tf,
                MarketFeature.feature_version == cfg.upstream_versions.features,
                MarketFeature.available_at <= as_of,
                MarketFeature.quality_status != "INVALID",
            )
            .order_by(MarketFeature.available_at.desc())
            .limit(1)
        ).first()
        if not row:
            return None, None
        return row[0], (row[1] or {})

    av5, f_5m = _latest_feat("5m")
    av15, f_15m = _latest_feat("15m")
    av1h, f_1h = _latest_feat("1h")
    av1d, f_1d = _latest_feat("1d")
    if not all([f_5m, f_15m, f_1h, f_1d]):
        return None, None, None

    def _latest_struct(tf: str):
        row = db.execute(
            select(StructureStateSnapshot)
            .where(
                StructureStateSnapshot.instrument_id == inst.id,
                StructureStateSnapshot.timeframe == tf,
                StructureStateSnapshot.structure_version == cfg.upstream_versions.market_structure,
                StructureStateSnapshot.available_at <= as_of,
            )
            .order_by(StructureStateSnapshot.available_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        return row

    s5 = _latest_struct("5m")
    s15 = _latest_struct("15m")
    s1h = _latest_struct("1h")
    s1d = _latest_struct("1d")

    s5_dict = (
        {
            "structure_state": s5.structure_state,
            "last_swing_high": float(s5.last_swing_high) if s5.last_swing_high is not None else None,
            "last_swing_low": float(s5.last_swing_low) if s5.last_swing_low is not None else None,
            "premium_discount_zone": s5.premium_discount_zone,
            "bos_bullish": 1 if (getattr(s5, "last_bos_direction", 0) or 0) > 0 else 0,
            "bos_bearish": 1 if (getattr(s5, "last_bos_direction", 0) or 0) < 0 else 0,
            "choch_bullish": 1 if (getattr(s5, "last_choch_direction", 0) or 0) > 0 else 0,
            "choch_bearish": 1 if (getattr(s5, "last_choch_direction", 0) or 0) < 0 else 0,
        }
        if s5
        else None
    )

    mcs = db.execute(
        select(MarketContextSnapshot)
        .where(
            MarketContextSnapshot.underlying == cfg.underlying,
            MarketContextSnapshot.timeframe == "5m",
            MarketContextSnapshot.configuration_version == cfg.upstream_versions.volatility,
            MarketContextSnapshot.as_of <= as_of,
        )
        .order_by(MarketContextSnapshot.as_of.desc())
        .limit(1)
    ).scalar_one_or_none()
    mcs_dict = (
        {
            "vix_value": mcs.vix_value,
            "volatility_regime": mcs.volatility_regime,
            "data_quality": mcs.data_quality,
        }
        if mcs
        else None
    )

    def _latest_rv(tf: str):
        r = db.execute(
            select(VolatilitySnapshot.realized_volatility, VolatilitySnapshot.vix_pct_change)
            .where(
                VolatilitySnapshot.underlying == cfg.underlying,
                VolatilitySnapshot.timeframe == tf,
                VolatilitySnapshot.configuration_version == cfg.upstream_versions.volatility,
                VolatilitySnapshot.available_at <= as_of,
            )
            .order_by(VolatilitySnapshot.available_at.desc())
            .limit(1)
        ).first()
        return (r[0], r[1]) if r else (None, None)

    _, vix_pct_5m = _latest_rv("5m")
    rv_1h, _ = _latest_rv("1h")
    rv_1d, _ = _latest_rv("1d")

    cand_rows = list(
        db.execute(
            select(DetectedPattern.direction, func.greatest(DetectedPattern.available_at, DetectedPattern.confirmed_at))
            .where(
                DetectedPattern.instrument_id == inst.id,
                DetectedPattern.pattern_version == cfg.upstream_versions.candlestick_patterns,
                DetectedPattern.confirmed_at.is_not(None),
                func.greatest(DetectedPattern.available_at, DetectedPattern.confirmed_at) <= as_of,
                func.greatest(DetectedPattern.available_at, DetectedPattern.confirmed_at) >= as_of - timedelta(minutes=30),
            )
        ).all()
    )
    cands_win = [{"category": r[0], "confirmed_at": r[1]} for r in cand_rows]

    cp_rows = list(
        db.execute(
            select(
                DetectedChartPattern.id,
                func.greatest(DetectedChartPattern.available_at, DetectedChartPattern.confirmed_at),
                DetectedChartPattern.breakout_direction,
                DetectedChartPattern.geometry_score,
                DetectedChartPattern.invalidation_level,
            )
            .where(
                DetectedChartPattern.instrument_id == inst.id,
                DetectedChartPattern.pattern_version == cfg.upstream_versions.chart_patterns,
                DetectedChartPattern.confirmed_at.is_not(None),
                func.greatest(DetectedChartPattern.available_at, DetectedChartPattern.confirmed_at) <= as_of,
                func.greatest(DetectedChartPattern.available_at, DetectedChartPattern.confirmed_at) >= as_of - timedelta(hours=4),
            )
        ).all()
    )
    cp_win = [
        {
            "id": r[0],
            "confirmed_at": r[1],
            "breakout_direction": r[2],
            "retest_confirmed_at": None,
            "geometry_score": r[3],
            "invalidation_level": r[4],
        }
        for r in cp_rows
    ]

    st_rows = list(
        db.execute(
            select(DetectedSetup.setup_name, DetectedSetup.direction)
            .where(
                DetectedSetup.instrument_id == inst.id,
                DetectedSetup.timeframe == "15m",
                DetectedSetup.setup_version == cfg.upstream_versions.intraday_setups,
                DetectedSetup.confirmed_at.is_not(None),
                func.greatest(DetectedSetup.available_at, DetectedSetup.confirmed_at) <= as_of,
                func.greatest(DetectedSetup.available_at, DetectedSetup.confirmed_at) >= as_of - timedelta(hours=2),
            )
        ).all()
    )
    st_win = [{"setup_name": r[0], "direction": r[1]} for r in st_rows]

    feat_dict: dict[str, Any] = {}
    feat_dict.update(extract_price_features(bars, len(bars) - 1, sess_open, sess_high, sess_low, gap_pct))
    feat_dict.update(extract_technical_features(f_5m, f_15m, f_1h, f_1d, bar.close))
    feat_dict.update(extract_pattern_features(cands_win, cp_win, as_of, bar.close))
    feat_dict.update(
        extract_structure_features(
            s5_dict,
            s15.structure_state if s15 else None,
            s1h.structure_state if s1h else None,
            s1d.structure_state if s1d else None,
            f_5m,
            bar.close,
        )
    )
    feat_dict.update(extract_setup_features(st_win))
    feat_dict.update(extract_volatility_features(f_5m, mcs_dict, vix_pct_5m, rv_1h, rv_1d, bar.close))
    feat_dict.update(extract_session_features(bar, f_5m))
    max_av = max(t for t in (av5, av15, av1h, av1d) if t is not None)
    return as_of, max_av, feat_dict


def _reject_response(
    *,
    horizon_minutes: int,
    model: Any,
    model_status: str,
    reasons: list[str],
) -> dict[str, Any]:
    return {
        "probability_up": None,
        "probability_down": None,
        "probability_sideways": None,
        "probability_move": None,
        "forecast_horizon_minutes": horizon_minutes,
        "calibration_status": model.calibration_status if model else "NOT_AVAILABLE",
        "model_status": model_status,
        "model_uid": model.model_uid if model else None,
        "research_only": True,
        "production_approved": False,
        "execution_authorized": False,
        "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
        "rejection_reasons": reasons,
    }


def predict_research_probabilities(
    *,
    db: Session,
    horizon_minutes: int = 15,
    decision_timestamp: datetime | None = None,
    available_at: datetime | None = None,
    feature_vector: dict[str, Any] | None = None,
    max_staleness_minutes: int = 10,
) -> dict[str, Any]:
    """
    Causal local research inference entrypoint.
    Strictly requires primary model provenance, checksum verification, canonical schema,
    decision/availability timestamps, freshness, and complete probability array validation.
    """
    horizon_name = f"{horizon_minutes}m"
    model = get_approved_research_model(db, horizon_name=horizon_name)
    if model is None:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=None,
            model_status="NOT_TRAINED",
            reasons=["NO_RESEARCH_MODEL_REGISTERED"],
        )

    ok, err = verify_model_artifact(model)
    if not ok:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="UNAVAILABLE",
            reasons=[err or "ARTIFACT_VALIDATION_FAILED"],
        )

    if not model.dataset_uid or not model.dataset_hash:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["MISSING_FEATURE_PROVENANCE"],
        )

    if decision_timestamp is None or available_at is None:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["MISSING_TIMESTAMPS"],
        )

    if available_at > decision_timestamp:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["LOOKAHEAD_AVAILABILITY_VIOLATION"],
        )

    if (decision_timestamp - available_at) > timedelta(minutes=max_staleness_minutes):
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["STALE_FEATURE_VECTOR"],
        )

    if not feature_vector:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="UNAVAILABLE",
            reasons=["MISSING_POINT_IN_TIME_FEATURES"],
        )

    schema_path_str = (model.hyperparameters_json or {}).get("feature_schema_path")
    if not schema_path_str or not Path(schema_path_str).exists():
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["MISSING_CANONICAL_SCHEMA"],
        )
    canon_cols = json.loads(Path(schema_path_str).read_text()).get("feature_list")
    if not isinstance(canon_cols, list) or not canon_cols:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["INVALID_CANONICAL_SCHEMA"],
        )

    missing_cols = [c for c in canon_cols if c not in feature_vector]
    if missing_cols:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=[f"MISSING_CANONICAL_FEATURES:{len(missing_cols)}"],
        )

    X_df = pd.DataFrame([{c: feature_vector[c] for c in canon_cols}], columns=canon_cols)
    try:
        estimator = load_portable_artifact(Path(model.artifact_path))
        probs = estimator.predict_proba(X_df)
    except Exception as exc:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="UNAVAILABLE",
            reasons=[f"ARTIFACT_LOAD_OR_PREDICT_ERROR:{type(exc).__name__}"],
        )

    valid_arr, arr_err = validate_probability_array(probs, estimator=estimator)
    if not valid_arr:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=[arr_err or "INVALID_PROBABILITY_ARRAY"],
        )

    row_p = np.asarray(probs, dtype=float)[0]
    if len(row_p) == 2:
        p_move = float(row_p[1])
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": round(1.0 - p_move, 6),
            "probability_move": round(p_move, 6),
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": model.approval_status,
            "model_uid": model.model_uid,
            "model_version": model.model_version,
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "rejection_reasons": [],
        }

    p_down, p_side, p_up = float(row_p[0]), float(row_p[1]), float(row_p[2])
    return {
        "probability_up": round(p_up, 6),
        "probability_down": round(p_down, 6),
        "probability_sideways": round(p_side, 6),
        "probability_move": round(p_up + p_down, 6),
        "forecast_horizon_minutes": horizon_minutes,
        "calibration_status": model.calibration_status,
        "model_status": model.approval_status,
        "model_uid": model.model_uid,
        "model_version": model.model_version,
        "research_only": True,
        "production_approved": False,
        "execution_authorized": False,
        "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
        "rejection_reasons": [],
    }
