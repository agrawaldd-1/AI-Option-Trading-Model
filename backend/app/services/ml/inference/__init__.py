import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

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


def validate_binary_move_probability(p_move: float | None, tol: float = 1e-4) -> tuple[bool, str | None]:
    if p_move is None or not math.isfinite(p_move):
        return False, "NON_FINITE_OR_NULL_PROBABILITY"
    if p_move < 0.0 or p_move > 1.0:
        return False, "PROBABILITY_OUT_OF_RANGE"
    if abs((p_move + (1.0 - p_move)) - 1.0) > tol:
        return False, "PROBABILITY_SUM_INVALID"
    return True, None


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
    Enforces checksum verification, canonical feature order, freshness/availability,
    and output probability validation. Never authorizes execution or production trading.
    """
    horizon_name = f"{horizon_minutes}m"
    model = get_approved_research_model(db, horizon_name=horizon_name)
    if model is None:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "probability_move": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": "NOT_AVAILABLE",
            "model_status": "NOT_TRAINED",
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "rejection_reasons": ["NO_RESEARCH_MODEL_REGISTERED"],
        }

    ok, err = verify_model_artifact(model)
    if not ok:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "probability_move": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": "UNAVAILABLE",
            "model_uid": model.model_uid,
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "rejection_reasons": [err or "ARTIFACT_VALIDATION_FAILED"],
        }

    if not feature_vector:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "probability_move": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": "UNAVAILABLE",
            "model_uid": model.model_uid,
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "rejection_reasons": ["MISSING_POINT_IN_TIME_FEATURES"],
        }

    if decision_timestamp is not None and available_at is not None:
        if available_at > decision_timestamp:
            return {
                "probability_up": None,
                "probability_down": None,
                "probability_sideways": None,
                "probability_move": None,
                "forecast_horizon_minutes": horizon_minutes,
                "calibration_status": model.calibration_status,
                "model_status": "REJECTED",
                "model_uid": model.model_uid,
                "research_only": True,
                "production_approved": False,
                "execution_authorized": False,
                "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
                "rejection_reasons": ["LOOKAHEAD_AVAILABILITY_VIOLATION"],
            }
        if (decision_timestamp - available_at) > timedelta(minutes=max_staleness_minutes):
            return {
                "probability_up": None,
                "probability_down": None,
                "probability_sideways": None,
                "probability_move": None,
                "forecast_horizon_minutes": horizon_minutes,
                "calibration_status": model.calibration_status,
                "model_status": "REJECTED",
                "model_uid": model.model_uid,
                "research_only": True,
                "production_approved": False,
                "execution_authorized": False,
                "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
                "rejection_reasons": ["STALE_FEATURE_VECTOR"],
            }

    schema_path_str = (model.hyperparameters_json or {}).get("feature_schema_path")
    if schema_path_str and Path(schema_path_str).exists():
        canon_cols = json.loads(Path(schema_path_str).read_text())["feature_list"]
    else:
        canon_cols = list(feature_vector.keys())

    missing_cols = [c for c in canon_cols if c not in feature_vector]
    if missing_cols:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "probability_move": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": "REJECTED",
            "model_uid": model.model_uid,
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "rejection_reasons": [f"MISSING_CANONICAL_FEATURES:{len(missing_cols)}"],
        }

    X_df = pd.DataFrame([{c: feature_vector[c] for c in canon_cols}], columns=canon_cols)
    try:
        estimator = load_portable_artifact(Path(model.artifact_path))
        probs = estimator.predict_proba(X_df)
    except Exception as exc:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "probability_move": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": "UNAVAILABLE",
            "model_uid": model.model_uid,
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "rejection_reasons": [f"ARTIFACT_LOAD_OR_PREDICT_ERROR:{type(exc).__name__}"],
        }

    row_p = probs[0]
    if len(row_p) == 2:
        p_move = float(row_p[1])
        valid_p, p_err = validate_binary_move_probability(p_move)
        if not valid_p:
            return {
                "probability_up": None,
                "probability_down": None,
                "probability_sideways": None,
                "probability_move": None,
                "forecast_horizon_minutes": horizon_minutes,
                "calibration_status": model.calibration_status,
                "model_status": "REJECTED",
                "model_uid": model.model_uid,
                "research_only": True,
                "production_approved": False,
                "execution_authorized": False,
                "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
                "rejection_reasons": [p_err or "INVALID_PROBABILITY"],
            }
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
    valid_p, p_err = validate_output_probabilities(p_up, p_down, p_side)
    if not valid_p:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "probability_move": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": "REJECTED",
            "model_uid": model.model_uid,
            "research_only": True,
            "production_approved": False,
            "execution_authorized": False,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "rejection_reasons": [p_err or "INVALID_PROBABILITIES"],
        }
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
