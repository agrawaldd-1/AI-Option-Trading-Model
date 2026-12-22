from typing import Any

from app.services.backtesting.configuration import BacktestConfig


def evaluate_frozen_ml_for_backtest(raw_movement_score: float, cfg: BacktestConfig) -> dict[str, Any]:
    passed = raw_movement_score >= cfg.frozen_ml_raw_threshold
    return {
        "model_uid": cfg.frozen_ml_model_uid,
        "policy_version": cfg.frozen_ml_policy_version,
        "horizon_minutes": 15,
        "decision": "ALLOW_RESEARCH_SIGNAL" if passed else "FILTERED_OUT",
        "raw_movement_score": raw_movement_score,
        "threshold_value": cfg.frozen_ml_raw_threshold,
        "authoritative": True,
        "diagnostic_only": False,
        "execution_authorized": False,
        "rejection_reasons": [] if passed else ["RAW_MOVEMENT_SCORE_BELOW_THRESHOLD"],
    }
