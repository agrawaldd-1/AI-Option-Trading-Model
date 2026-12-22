import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.services.ml.configuration import load_ml_config
from app.services.ml.point_in_time import assemble_point_in_time_dataset
from app.services.ml.registry import (
    get_approved_research_model,
    load_portable_artifact,
    verify_model_artifact,
)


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
    horizon_minutes: int = 15,
) -> tuple[datetime | None, datetime | None, dict[str, Any] | None]:
    """
    Reconstruct genuine point-in-time features for the latest valid NIFTY 5M bar
    using the exact shared assemble_point_in_time_dataset causal assembly path.
    Returns (decision_timestamp=candle_start, available_at=candle_close, feature_vector).
    """
    cfg = load_ml_config()
    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    if inst is None:
        return None, None, None
    latest_ts = db.execute(
        select(MarketCandle.timestamp)
        .where(
            MarketCandle.instrument_id == inst.id,
            MarketCandle.timeframe == "5m",
            MarketCandle.quality_status == "VALID",
        )
        .order_by(MarketCandle.timestamp.desc())
        .limit(1)
    ).scalar_one_or_none()
    if latest_ts is None:
        return None, None, None

    horizon = next((h for h in cfg.forecast_horizons if h.name == f"{horizon_minutes}m"), cfg.forecast_horizons[0])
    df, _ = assemble_point_in_time_dataset(
        db=db,
        config=cfg,
        research_profile="SPOT_RESEARCH_BASELINE",
        horizon=horizon,
        target_timestamps={latest_ts},
    )
    if df.empty:
        return latest_ts, latest_ts + timedelta(minutes=5), None
    row = df.iloc[-1]
    meta_cols = {"decision_timestamp", "available_at", "max_source_available_at", "session_date_ist", "spot_close"}
    feat_dict = {
        c: (None if pd.isna(row[c]) else float(row[c]))
        for c in df.columns
        if c not in meta_cols
    }
    return row["decision_timestamp"].to_pydatetime(), row["available_at"].to_pydatetime(), feat_dict


def _reject_response(
    *,
    horizon_minutes: int,
    model: Any,
    model_status: str,
    reasons: list[str],
    decision_timestamp: datetime | None = None,
    available_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "probability_up": None,
        "probability_down": None,
        "probability_sideways": None,
        "probability_move": None,
        "decision_timestamp": decision_timestamp.isoformat() if decision_timestamp else None,
        "available_at": available_at.isoformat() if available_at else None,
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
    inference_time: datetime | None = None,
    feature_vector: dict[str, Any] | None = None,
    max_staleness_minutes: int = 10,
) -> dict[str, Any]:
    """
    Causal local research inference entrypoint.
    Timestamp semantics:
      - decision_timestamp: 5M candle-start key
      - available_at: completed-candle availability time (>= decision_timestamp + 5m)
      - inference_time: evaluation time (defaults to available_at; never allowed before candle close)
    """
    horizon_name = f"{horizon_minutes}m"
    model = get_approved_research_model(db, horizon_name=horizon_name)
    if model is None:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=None,
            model_status="NOT_TRAINED",
            reasons=["NO_RESEARCH_MODEL_REGISTERED"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    ok, err = verify_model_artifact(model)
    if not ok:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="UNAVAILABLE",
            reasons=[err or "ARTIFACT_VALIDATION_FAILED"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    if not model.dataset_uid or not model.dataset_hash:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["MISSING_FEATURE_PROVENANCE"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    if decision_timestamp is None or available_at is None:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["MISSING_TIMESTAMPS"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    candle_close_time = decision_timestamp + timedelta(minutes=5)
    eval_time = inference_time if inference_time is not None else available_at
    if eval_time < candle_close_time or available_at < candle_close_time:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["PREDICTION_BEFORE_CANDLE_CLOSE"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    if available_at > eval_time:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["LOOKAHEAD_AVAILABILITY_VIOLATION"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    if (eval_time - available_at) > timedelta(minutes=max_staleness_minutes):
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["STALE_FEATURE_VECTOR"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    if not feature_vector:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="UNAVAILABLE",
            reasons=["MISSING_POINT_IN_TIME_FEATURES"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    schema_path_str = (model.hyperparameters_json or {}).get("feature_schema_path")
    if not schema_path_str or not Path(schema_path_str).exists():
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["MISSING_CANONICAL_SCHEMA"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )
    canon_cols = json.loads(Path(schema_path_str).read_text()).get("feature_list")
    if not isinstance(canon_cols, list) or not canon_cols:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=["INVALID_CANONICAL_SCHEMA"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    missing_cols = [c for c in canon_cols if c not in feature_vector]
    if missing_cols:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=[f"MISSING_CANONICAL_FEATURES:{len(missing_cols)}"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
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
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    valid_arr, arr_err = validate_probability_array(probs, estimator=estimator)
    if not valid_arr:
        return _reject_response(
            horizon_minutes=horizon_minutes,
            model=model,
            model_status="REJECTED",
            reasons=[arr_err or "INVALID_PROBABILITY_ARRAY"],
            decision_timestamp=decision_timestamp,
            available_at=available_at,
        )

    row_p = np.asarray(probs, dtype=float)[0]
    if len(row_p) == 2:
        p_move = float(row_p[1])
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": round(1.0 - p_move, 6),
            "probability_move": round(p_move, 6),
            "decision_timestamp": decision_timestamp.isoformat(),
            "available_at": available_at.isoformat(),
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
        "decision_timestamp": decision_timestamp.isoformat(),
        "available_at": available_at.isoformat(),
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


def evaluate_frozen_research_decision(
    *,
    decision_timestamp: datetime | None,
    available_at: datetime | None,
    feature_vector: dict[str, Any] | None,
    strategy_direction: str = "NO_TRADE",
    inference_time: datetime | None = None,
    max_staleness_minutes: int = 10,
    policy_path: Path | None = None,
) -> dict[str, Any]:
    """
    Auditable Phase 11D.5 frozen research decision entrypoint.
    - Preserves explicit distinction between raw_movement_score (binary_movement_pipeline.joblib)
      and calibrated_movement_probability (binary_movement_calibrator_sigmoid.joblib).
    - Applies the frozen 30% operating threshold strictly to raw_movement_score.
    - Rejects incomplete, stale, future-available, non-finite, or schema-incompatible inputs.
    - Never authorizes live execution or interprets movement probability as directional/win probability.
    """
    from app.services.ml.frozen_policy import load_frozen_research_policy, verify_frozen_policy_artifacts

    policy = load_frozen_research_policy(policy_path)
    cand = policy["primary_candidate"]
    op = policy["operating_point"]
    threshold = float(op["threshold_value"])

    def _reject(reasons: list[str], feat_avail: str = "UNAVAILABLE") -> dict[str, Any]:
        return {
            "decision": "REJECTED",
            "strategy_direction": strategy_direction,
            "policy_version": policy["policy_version"],
            "model_uid": cand["model_uid"],
            "raw_artifact_checksum": cand["raw_artifact_checksum"],
            "calibrated_artifact_checksum": cand["calibrated_artifact_checksum"],
            "feature_schema_checksum": cand["feature_schema_checksum"],
            "decision_timestamp": decision_timestamp.isoformat() if decision_timestamp else None,
            "available_at": available_at.isoformat() if available_at else None,
            "feature_availability": feat_avail,
            "raw_movement_score": None,
            "calibrated_movement_probability": None,
            "threshold_value": threshold,
            "threshold_score_type": op["score_type"],
            "rejection_reasons": reasons,
            "interpretation_notice": "Movement score/probability is not directional accuracy and not an options win probability.",
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "live_trading_enabled": False,
            "holdout_status": policy["holdout_status"],
        }

    ok_art, art_reasons = verify_frozen_policy_artifacts(policy)
    if not ok_art:
        return _reject(art_reasons)

    if strategy_direction not in ("BUY_CE", "BUY_PE", "NO_TRADE"):
        return _reject([f"INVALID_STRATEGY_DIRECTION:{strategy_direction}"])

    if decision_timestamp is None or available_at is None:
        return _reject(["MISSING_TIMESTAMPS"])

    candle_close_time = decision_timestamp + timedelta(minutes=5)
    eval_time = inference_time if inference_time is not None else available_at
    if eval_time < candle_close_time or available_at < candle_close_time:
        return _reject(["PREDICTION_BEFORE_CANDLE_CLOSE"], feat_avail="PRE_CANDLE_CLOSE")
    if available_at > eval_time:
        return _reject(["LOOKAHEAD_AVAILABILITY_VIOLATION"], feat_avail="FUTURE_AVAILABLE")
    if (eval_time - available_at) > timedelta(minutes=max_staleness_minutes):
        return _reject(["STALE_FEATURE_VECTOR"], feat_avail="STALE")
    if not feature_vector:
        return _reject(["MISSING_POINT_IN_TIME_FEATURES"], feat_avail="MISSING")

    canon_cols = json.loads(Path(cand["feature_schema_path"]).read_text(encoding="utf-8")).get("feature_list")
    if not isinstance(canon_cols, list) or len(canon_cols) != int(cand["n_features"]):
        return _reject(["INVALID_CANONICAL_SCHEMA"])

    missing_cols = [c for c in canon_cols if c not in feature_vector]
    if missing_cols:
        return _reject([f"MISSING_CANONICAL_FEATURES:{len(missing_cols)}"], feat_avail="INCOMPLETE")

    ordered_vals: dict[str, float] = {}
    non_finite_cols: list[str] = []
    for c in canon_cols:
        v = feature_vector[c]
        try:
            fv = float(v)
        except (TypeError, ValueError):
            non_finite_cols.append(c)
            continue
        if not math.isfinite(fv):
            non_finite_cols.append(c)
            continue
        ordered_vals[c] = fv
    if non_finite_cols:
        return _reject([f"NON_FINITE_FEATURES:{len(non_finite_cols)}"], feat_avail="NON_FINITE")

    X_df = pd.DataFrame([ordered_vals], columns=canon_cols)
    try:
        raw_est = load_portable_artifact(Path(cand["raw_artifact_path"]))
        cal_est = load_portable_artifact(Path(cand["calibrated_artifact_path"]))
        raw_probs = raw_est.predict_proba(X_df)
        cal_probs = cal_est.predict_proba(X_df)
    except Exception as exc:
        return _reject([f"ARTIFACT_LOAD_OR_PREDICT_ERROR:{type(exc).__name__}"], feat_avail="AVAILABLE")

    ok_raw, err_raw = validate_probability_array(raw_probs, estimator=raw_est)
    if not ok_raw:
        return _reject([f"RAW_{err_raw}"], feat_avail="AVAILABLE")
    ok_cal, err_cal = validate_probability_array(cal_probs, estimator=cal_est)
    if not ok_cal:
        return _reject([f"CALIBRATED_{err_cal}"], feat_avail="AVAILABLE")

    raw_score = float(np.asarray(raw_probs, dtype=float)[0][1])
    cal_prob = float(np.asarray(cal_probs, dtype=float)[0][1])

    rej: list[str] = []
    if strategy_direction == "NO_TRADE":
        decision = "NO_TRADE"
        rej.append("STRATEGY_NO_TRADE")
    elif raw_score >= threshold:
        decision = "ALLOW_RESEARCH_SIGNAL"
    else:
        decision = "FILTERED_OUT"
        rej.append("RAW_MOVEMENT_SCORE_BELOW_THRESHOLD")

    return {
        "decision": decision,
        "strategy_direction": strategy_direction,
        "policy_version": policy["policy_version"],
        "model_uid": cand["model_uid"],
        "raw_artifact_checksum": cand["raw_artifact_checksum"],
        "calibrated_artifact_checksum": cand["calibrated_artifact_checksum"],
        "feature_schema_checksum": cand["feature_schema_checksum"],
        "decision_timestamp": decision_timestamp.isoformat(),
        "available_at": available_at.isoformat(),
        "feature_availability": "AVAILABLE",
        "raw_movement_score": round(raw_score, 6),
        "calibrated_movement_probability": round(cal_prob, 6),
        "threshold_value": threshold,
        "threshold_score_type": op["score_type"],
        "rejection_reasons": rej,
        "interpretation_notice": "Movement score/probability is not directional accuracy and not an options win probability.",
        "research_only": True,
        "production_approved": False,
        "execution_authorized": False,
        "live_trading_enabled": False,
        "holdout_status": policy["holdout_status"],
    }
