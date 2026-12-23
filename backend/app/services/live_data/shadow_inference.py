from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.strategies import StrategyDecisionLedger
from app.services.live_data.strategy_updates import ONLINE_STRATEGY_DATASET_IDENTITY
from app.services.ml.frozen_policy import load_frozen_research_policy
from app.services.ml.inference import run_authoritative_frozen_decision

EXPECTED_PRIMARY_CANDIDATE_UID = "full_99_baseline_control_binary_lr_906a5473"
EXPECTED_POLICY_VERSION = "11d5.1.0"
EXPECTED_FEATURE_COUNT = 99


def run_shadow_ml_inference(
    db: Session,
    *,
    as_of_timestamp: datetime | None = None,
    require_live_ledger: bool = False,
    bypass_safety_gate_for_test: bool = False,
) -> dict[str, Any]:
    """
    Execute research-only shadow inference using the frozen 11d5.1.0 model
    (`full_99_baseline_control_binary_lr_906a5473`) and canonical 99-feature schema.
    Remains disabled unless LIVE_PIPELINE_INFERENCE_ENABLED=true.
    """
    if not bypass_safety_gate_for_test and not get_settings().LIVE_PIPELINE_INFERENCE_ENABLED:
        return {
            "status": "DISABLED_BY_SAFETY_LOCK",
            "reason": "LIVE_PIPELINE_INFERENCE_ENABLED is false until causal parity is verified.",
            "execution_authorized": False,
        }
    policy = load_frozen_research_policy()
    cand = policy.get("primary_candidate", {})
    if cand.get("model_uid") != EXPECTED_PRIMARY_CANDIDATE_UID:
        return {"status": "FAILED_CLOSED", "reason": "PRIMARY_CANDIDATE_MISMATCH", "execution_authorized": False}
    if policy.get("policy_version") != EXPECTED_POLICY_VERSION:
        return {"status": "FAILED_CLOSED", "reason": "POLICY_VERSION_MISMATCH", "execution_authorized": False}
    if int(cand.get("n_features", 0)) != EXPECTED_FEATURE_COUNT:
        return {"status": "FAILED_CLOSED", "reason": "FEATURE_COUNT_MISMATCH", "execution_authorized": False}

    live_ledger = db.execute(
        select(StrategyDecisionLedger)
        .where(StrategyDecisionLedger.research_profile == ONLINE_STRATEGY_DATASET_IDENTITY)
        .order_by(StrategyDecisionLedger.decision_timestamp.desc())
        .limit(1)
    ).scalar_one_or_none()
    if require_live_ledger and live_ledger is None:
        return {
            "status": "FAILED_CLOSED",
            "reason": "MISSING_LIVE_STRATEGY_LEDGER",
            "execution_authorized": False,
        }

    if as_of_timestamp is None:
        res = run_authoritative_frozen_decision(db, mode="LATEST", horizon_minutes=15, persist_audit=True)
    else:
        res = run_authoritative_frozen_decision(
            db, mode="HISTORICAL_REPLAY", as_of_timestamp=as_of_timestamp, horizon_minutes=15, persist_audit=True
        )
    if live_ledger is not None:
        res["live_strategy_ledger"] = {
            "research_profile": live_ledger.research_profile,
            "decision_timestamp": live_ledger.decision_timestamp.isoformat(),
            "decision": live_ledger.decision,
            "source_episode_key": live_ledger.source_episode_key,
        }
    res["execution_authorized"] = False
    return res
