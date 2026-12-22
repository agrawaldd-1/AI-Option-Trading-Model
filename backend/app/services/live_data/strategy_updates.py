from typing import Any

from sqlalchemy.orm import Session

from app.services.live_data.feature_updates import compute_incremental_live_features

ONLINE_STRATEGY_DATASET_IDENTITY = "ONLINE_LIVE_STRATEGY_V1"


def evaluate_live_strategy_on_completed_candle(
    db: Session,
    *,
    horizon_minutes: int = 15,
) -> dict[str, Any]:
    """
    Evaluate live strategy readiness on completed 5m bars using isolated live
    dataset identity. Fails closed when upstream features are incomplete or stale.
    """
    feat_res = compute_incremental_live_features(db, horizon_minutes=horizon_minutes)
    if feat_res.get("status") != "READY":
        return {
            "status": "FAILED_CLOSED",
            "reason": feat_res.get("reason", "UPSTREAM_FEATURES_NOT_READY"),
            "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
            "execution_authorized": False,
        }
    return {
        "status": "READY",
        "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
        "decision_timestamp": feat_res["decision_timestamp"],
        "available_at": feat_res["available_at"],
        "execution_authorized": False,
    }


__all__ = ["ONLINE_STRATEGY_DATASET_IDENTITY", "evaluate_live_strategy_on_completed_candle"]
