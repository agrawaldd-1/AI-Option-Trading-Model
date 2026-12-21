import math
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.services.ml.registry import get_approved_research_model, verify_model_artifact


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


def predict_research_probabilities(
    *,
    db: Session,
    horizon_minutes: int = 15,
    decision_timestamp: datetime | None = None,
    feature_vector: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Causal local inference entrypoint.
    Returns honest NOT_TRAINED / unavailable state until a validated Colab model is registered.
    """
    horizon_name = f"{horizon_minutes}m"
    model = get_approved_research_model(db, horizon_name=horizon_name)
    if model is None:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": "NOT_AVAILABLE",
            "model_status": "NOT_TRAINED",
            "execution_authorized": False,
            "rejection_reasons": ["NO_APPROVED_RESEARCH_MODEL_REGISTERED"],
        }

    ok, err = verify_model_artifact(model)
    if not ok:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": "UNAVAILABLE",
            "execution_authorized": False,
            "rejection_reasons": [err or "ARTIFACT_VALIDATION_FAILED"],
        }

    if not feature_vector:
        return {
            "probability_up": None,
            "probability_down": None,
            "probability_sideways": None,
            "forecast_horizon_minutes": horizon_minutes,
            "calibration_status": model.calibration_status,
            "model_status": "UNAVAILABLE",
            "execution_authorized": False,
            "rejection_reasons": ["MISSING_POINT_IN_TIME_FEATURES"],
        }

    return {
        "probability_up": None,
        "probability_down": None,
        "probability_sideways": None,
        "forecast_horizon_minutes": horizon_minutes,
        "calibration_status": model.calibration_status,
        "model_status": "UNAVAILABLE",
        "execution_authorized": False,
        "rejection_reasons": ["INFERENCE_ARTIFACT_LOADER_NOT_ACTIVATED_BEFORE_TRAINING"],
    }
