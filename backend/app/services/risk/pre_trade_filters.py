import math

from app.services.risk.configuration import RiskConfig
from app.services.risk.schemas import RiskEvaluationRequest


def validate_pre_trade_inputs(req: RiskEvaluationRequest, cfg: RiskConfig) -> tuple[bool, list[str]]:
    """
    Validate strategy signal, frozen ML provenance, finite scores, and spot data quality.
    Fails closed on missing, stale, diagnostic-only, non-finite, or rejected ML outputs.
    """
    reasons: list[str] = []
    if req.strategy_direction == "NO_TRADE":
        reasons.append("STRATEGY_NO_TRADE")
    if not req.source_episode_key:
        reasons.append("MISSING_STRATEGY_EPISODE_KEY")

    ml = req.ml_decision or {}
    if not ml:
        reasons.append("MISSING_FROZEN_ML_DECISION")
        return False, reasons

    if req.mode != "SYNTHETIC_DIAGNOSTIC":
        if ml.get("diagnostic_only") is True or ml.get("authoritative") is not True:
            reasons.append("DIAGNOSTIC_OR_UNAUTHORIZED_ML_INPUT")

    pin = cfg.frozen_ml_pin
    if ml.get("model_uid") != pin.model_uid:
        reasons.append("UNPINNED_ML_MODEL_UID")
    if ml.get("policy_version") != pin.policy_version:
        reasons.append("UNPINNED_ML_POLICY_VERSION")
    if int(ml.get("horizon_minutes", 0)) != pin.horizon_minutes:
        reasons.append("UNPINNED_ML_HORIZON")
    if ml.get("execution_authorized") is not False:
        reasons.append("UNEXPECTED_ML_EXECUTION_AUTHORIZATION")

    ml_dec = ml.get("decision")
    if ml_dec == "REJECTED":
        for r in ml.get("rejection_reasons", []):
            reasons.append(f"ML_REJECTED:{r}")
        if not ml.get("rejection_reasons"):
            reasons.append("ML_DECISION_REJECTED")
    elif ml_dec == "FILTERED_OUT":
        reasons.append("ML_RAW_SCORE_BELOW_THRESHOLD")
    elif ml_dec != "ALLOW_RESEARCH_SIGNAL":
        reasons.append(f"ML_DECISION_NOT_ALLOWED:{ml_dec}")

    raw_score = ml.get("raw_movement_score")
    try:
        raw_f = float(raw_score) if raw_score is not None else float("nan")
    except (TypeError, ValueError):
        raw_f = float("nan")
    if not math.isfinite(raw_f):
        reasons.append("NON_FINITE_ML_RAW_SCORE")
    elif raw_f < pin.raw_threshold:
        if "ML_RAW_SCORE_BELOW_THRESHOLD" not in reasons:
            reasons.append("ML_RAW_SCORE_BELOW_THRESHOLD")

    if req.spot_context is None:
        reasons.append("MISSING_SPOT_CONTEXT")
    else:
        if req.spot_context.data_quality_status != "VALID":
            reasons.append(f"INVALID_SPOT_DATA_QUALITY:{req.spot_context.data_quality_status}")
        if not math.isfinite(req.spot_context.spot_price) or req.spot_context.spot_price <= 0:
            reasons.append("INVALID_SPOT_PRICE")

    return len(reasons) == 0, reasons
