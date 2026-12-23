from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.ml import MLResearchDecisionLog
from app.models.strategies import StrategyDecisionLedger
from app.services.live_data.strategy_updates import (
    ONLINE_STRATEGY_DATASET_IDENTITY,
    evaluate_live_strategy_on_completed_candle,
)
from app.services.ml.frozen_policy import load_frozen_research_policy, verify_frozen_policy_artifacts
from app.services.ml.inference import evaluate_frozen_research_decision

EXPECTED_PRIMARY_CANDIDATE_UID = "full_99_baseline_control_binary_lr_906a5473"
EXPECTED_POLICY_VERSION = "11d5.1.0"
EXPECTED_FEATURE_COUNT = 99
EXPECTED_THRESHOLD = 0.35357199572141323


def run_shadow_ml_inference(
    db: Session,
    *,
    as_of_timestamp: datetime | None = None,
    candle_timestamp: datetime | None = None,
    max_staleness_seconds: float = 900.0,
    live_upstream_mode: bool = False,
    persist_audit: bool = True,
    bypass_safety_gate_for_test: bool = False,
) -> dict[str, Any]:
    """
    Execute research-only shadow inference using the frozen 11d5.1.0 model
    (`full_99_baseline_control_binary_lr_906a5473`), canonical 99-feature vector,
    and genuine live `ONLINE_LIVE_STRATEGY_V1` strategy ledger for the same causal
    decision timestamp. Never substitutes historical strategy decisions or places orders.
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
    if abs(float(policy.get("operating_point", {}).get("threshold_value", 0.0)) - EXPECTED_THRESHOLD) > 1e-12:
        return {"status": "FAILED_CLOSED", "reason": "FROZEN_THRESHOLD_MISMATCH", "execution_authorized": False}

    art_ok, art_reasons = verify_frozen_policy_artifacts(policy)
    if not art_ok:
        return {
            "status": "FAILED_CLOSED",
            "decision": "REJECTED",
            "rejection_reasons": art_reasons,
            "execution_authorized": False,
        }

    eval_time = as_of_timestamp or datetime.now(timezone.utc)
    if eval_time.tzinfo is None:
        eval_time = eval_time.replace(tzinfo=timezone.utc)

    strat_res = evaluate_live_strategy_on_completed_candle(
        db,
        horizon_minutes=15,
        max_staleness_seconds=max_staleness_seconds,
        candle_timestamp=candle_timestamp,
        as_of_timestamp=eval_time,
        live_upstream_mode=live_upstream_mode,
        persist_ledger=persist_audit,
        bypass_safety_gate_for_test=bypass_safety_gate_for_test,
    )
    if strat_res.get("status") != "READY":
        reason = strat_res.get("reason", "LIVE_STRATEGY_FAILED_CLOSED")
        raw_dec_ts = strat_res.get("decision_timestamp")
        fail_dec_ts = datetime.fromisoformat(raw_dec_ts) if raw_dec_ts else candle_timestamp
        if persist_audit and fail_dec_ts is not None:
            if fail_dec_ts.tzinfo is None:
                fail_dec_ts = fail_dec_ts.replace(tzinfo=timezone.utc)
            stmt = (
                pg_insert(MLResearchDecisionLog)
                .values(
                    mode="LIVE_SHADOW",
                    as_of_timestamp=eval_time,
                    inference_timestamp=eval_time,
                    decision_timestamp=fail_dec_ts,
                    available_at=eval_time,
                    model_uid=cand["model_uid"],
                    model_version=policy["policy_version"],
                    policy_version=policy["policy_version"],
                    horizon_minutes=15,
                    raw_movement_score=None,
                    calibrated_movement_probability=None,
                    threshold_value=float(policy["operating_point"]["threshold_value"]),
                    strategy_direction="NO_TRADE",
                    strategy_name="LIVE_PIPELINE_FAIL_CLOSED",
                    decision="REJECTED",
                    rejection_reasons_json=[reason],
                    feature_provenance_json={
                        "source": "ONLINE_LIVE_PIPELINE",
                        "live_upstream_mode": live_upstream_mode,
                    },
                    execution_authorized=False,
                    created_at=datetime.now(timezone.utc),
                )
                .on_conflict_do_nothing(constraint="uq_ml_res_dec_audit")
            )
            db.execute(stmt)
            db.commit()
        return {
            "status": "FAILED_CLOSED",
            "decision": "REJECTED",
            "reason": reason,
            "rejection_reasons": [reason],
            "execution_authorized": False,
        }

    dec_ts = datetime.fromisoformat(strat_res["decision_timestamp"])
    avail_ts = datetime.fromisoformat(strat_res["available_at"])
    if persist_audit:
        live_ledger = db.execute(
            select(StrategyDecisionLedger)
            .where(
                StrategyDecisionLedger.research_profile == ONLINE_STRATEGY_DATASET_IDENTITY,
                StrategyDecisionLedger.decision_timestamp == dec_ts,
            )
            .limit(1)
        ).scalar_one_or_none()
        if live_ledger is None:
            return {
                "status": "FAILED_CLOSED",
                "decision": "REJECTED",
                "rejection_reasons": ["MISSING_LIVE_STRATEGY_LEDGER"],
                "execution_authorized": False,
            }

    prov = {
        "source": "ONLINE_LIVE_PIPELINE",
        "feature_dataset_identity": "ONLINE_LIVE_FEATURES_V1",
        "strategy_dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
        "strategy_version": "1.0.3",
        "source_episode_key": strat_res.get("source_episode_key"),
        "feature_count": strat_res["feature_count"],
    }
    res = evaluate_frozen_research_decision(
        decision_timestamp=dec_ts,
        available_at=avail_ts,
        feature_vector=strat_res["feature_vector"],
        strategy_direction=strat_res["decision"],
        inference_time=eval_time,
        horizon_minutes=15,
        authoritative=True,
        mode="LIVE_SHADOW",
        strategy_name=strat_res["strategy_name"],
        feature_provenance=prov,
    )
    res["live_strategy_ledger"] = {
        "research_profile": ONLINE_STRATEGY_DATASET_IDENTITY,
        "decision_timestamp": dec_ts.isoformat(),
        "decision": strat_res["decision"],
        "strategy_name": strat_res["strategy_name"],
        "source_episode_key": strat_res.get("source_episode_key"),
    }

    if persist_audit:
        stmt = (
            pg_insert(MLResearchDecisionLog)
            .values(
                mode="LIVE_SHADOW",
                as_of_timestamp=eval_time,
                inference_timestamp=eval_time,
                decision_timestamp=dec_ts,
                available_at=avail_ts,
                model_uid=cand["model_uid"],
                model_version=policy["policy_version"],
                policy_version=policy["policy_version"],
                horizon_minutes=15,
                raw_movement_score=res["raw_movement_score"],
                calibrated_movement_probability=res["calibrated_movement_probability"],
                threshold_value=res["threshold_value"],
                strategy_direction=strat_res["decision"],
                strategy_name=strat_res["strategy_name"],
                decision=res["decision"],
                rejection_reasons_json=res["rejection_reasons"],
                feature_provenance_json=prov,
                execution_authorized=False,
                created_at=datetime.now(timezone.utc),
            )
            .on_conflict_do_nothing(constraint="uq_ml_res_dec_audit")
        )
        db.execute(stmt)
        db.commit()
        res["audit_logged"] = True

    res["execution_authorized"] = False
    return res
