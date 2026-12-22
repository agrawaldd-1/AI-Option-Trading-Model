from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.services.ml.frozen_policy import load_frozen_research_policy
from app.services.ml.inference import run_authoritative_frozen_decision

EXPECTED_PRIMARY_CANDIDATE_UID = "full_99_baseline_control_binary_lr_906a5473"
EXPECTED_POLICY_VERSION = "11d5.1.0"
EXPECTED_FEATURE_COUNT = 99


def run_shadow_ml_inference(db: Session, *, as_of_timestamp: datetime | None = None) -> dict[str, Any]:
    """
    Execute research-only shadow inference using the frozen 11d5.1.0 model
    (`full_99_baseline_control_binary_lr_906a5473`) and canonical 99-feature schema.
    Fails closed when upstream features or policy invariants are not satisfied.
    Never generates orders or exposes independent holdout outcome metrics.
    """
    policy = load_frozen_research_policy()
    cand = policy.get("primary_candidate", {})
    if cand.get("candidate_uid") != EXPECTED_PRIMARY_CANDIDATE_UID:
        return {"status": "FAILED_CLOSED", "reason": "PRIMARY_CANDIDATE_MISMATCH", "execution_authorized": False}
    if policy.get("policy_version") != EXPECTED_POLICY_VERSION:
        return {"status": "FAILED_CLOSED", "reason": "POLICY_VERSION_MISMATCH", "execution_authorized": False}
    if int(cand.get("feature_count", 0)) != EXPECTED_FEATURE_COUNT:
        return {"status": "FAILED_CLOSED", "reason": "FEATURE_COUNT_MISMATCH", "execution_authorized": False}

    if as_of_timestamp is None:
        return run_authoritative_frozen_decision(db, mode="LATEST", horizon_minutes=15, persist_audit=True)
    return run_authoritative_frozen_decision(
        db, mode="HISTORICAL_REPLAY", as_of_timestamp=as_of_timestamp, horizon_minutes=15, persist_audit=True
    )
