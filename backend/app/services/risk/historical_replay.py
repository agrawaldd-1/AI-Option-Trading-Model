import json
import time
import tracemalloc
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.risk import RiskAuditReport, RiskReplayJob
from app.models.strategies import StrategyDecisionLedger
from app.services.ml.frozen_policy import load_frozen_research_policy
from app.services.ml.inference import load_portable_artifact
from app.services.risk.configuration import load_risk_config
from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.schemas import RiskEvaluationRequest, SpotContextInput

VAL_PARQUET = Path("/data/ml_root/ml_exports/meta_dataset_v1.0.1/validation.parquet")


def run_historical_risk_replay(
    db: Session,
    *,
    max_rows: int = 100,
    account_uid: str = "SIM_RESEARCH_DEFAULT",
) -> dict[str, Any]:
    """
    Evaluate historical risk eligibility using Phase 10.3 StrategyDecisionLedger signals
    and frozen ML research decisions (binary_movement_pipeline.joblib on validation.parquet).
    Clearly separates:
      - HISTORICAL_DATA_ELIGIBILITY (missing intraday options chain / verified historical lot sizes)
      - SYNTHETIC_RISK_VALIDATION (handled separately in synthetic unit/API tests)
      - RESEARCH_PROPOSALS (0 fabricated options P&L)
    """
    cfg, cfg_hash = load_risk_config()
    job_uid = f"rjob_{uuid.uuid4().hex[:12]}"
    t0 = time.perf_counter()
    tracemalloc.start()

    job = RiskReplayJob(
        job_uid=job_uid,
        config_version=cfg.version,
        status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()

    pin = cfg.frozen_ml_pin
    policy = load_frozen_research_policy()
    cand = policy["primary_candidate"]
    raw_est = load_portable_artifact(Path(cand["raw_artifact_path"]))
    canon_cols = json.loads(Path(cand["feature_schema_path"]).read_text(encoding="utf-8"))["feature_list"]

    score_by_ts: dict[datetime, float] = {}
    if VAL_PARQUET.exists():
        val_df = pd.read_parquet(VAL_PARQUET).head(max_rows)
        probs = raw_est.predict_proba(val_df[canon_cols])[:, 1]
        for idx, (_, r) in enumerate(val_df.iterrows()):
            ts_k = pd.Timestamp(r["decision_timestamp"]).to_pydatetime()
            if ts_k.tzinfo is None:
                ts_k = ts_k.replace(tzinfo=timezone.utc)
            score_by_ts[ts_k] = float(probs[idx])

    led_rows = list(
        db.execute(
            select(StrategyDecisionLedger)
            .where(
                StrategyDecisionLedger.underlying == "NIFTY",
                StrategyDecisionLedger.timeframe == "5m",
                StrategyDecisionLedger.research_profile == "SPOT_RESEARCH_BASELINE",
                StrategyDecisionLedger.strategy_version == "1.0.3",
                StrategyDecisionLedger.dataset_version == "pg_strat_41fa91b6913b",
                StrategyDecisionLedger.decision.in_(("BUY_CE", "BUY_PE")),
                StrategyDecisionLedger.decision_timestamp.in_(list(score_by_ts.keys())) if score_by_ts else True,
            )
            .order_by(StrategyDecisionLedger.decision_timestamp.desc())
            .limit(max_rows)
        )
        .scalars()
        .all()
    )

    reason_counts: Counter[str] = Counter()
    approved_cnt = 0
    rejected_cnt = 0
    dq_rejected_cnt = 0

    for led in led_rows:
        dec_ts = led.decision_timestamp if led.decision_timestamp.tzinfo else led.decision_timestamp.replace(tzinfo=timezone.utc)
        av_ts = dec_ts + timedelta(minutes=5)
        raw_score = score_by_ts.get(dec_ts)
        if raw_score is None:
            ml_dec_str = "REJECTED"
            ml_rej = ["MISSING_POINT_IN_TIME_FEATURES"]
        elif raw_score >= pin.raw_threshold:
            ml_dec_str = "ALLOW_RESEARCH_SIGNAL"
            ml_rej = []
        else:
            ml_dec_str = "FILTERED_OUT"
            ml_rej = ["RAW_MOVEMENT_SCORE_BELOW_THRESHOLD"]

        ml_res = {
            "model_uid": pin.model_uid,
            "policy_version": pin.policy_version,
            "horizon_minutes": pin.horizon_minutes,
            "decision": ml_dec_str,
            "raw_movement_score": raw_score,
            "threshold_value": pin.raw_threshold,
            "authoritative": True,
            "diagnostic_only": False,
            "execution_authorized": False,
            "rejection_reasons": ml_rej,
        }
        req = RiskEvaluationRequest(
            mode="HISTORICAL_REPLAY",
            account_uid=account_uid,
            as_of_timestamp=av_ts,
            decision_timestamp=dec_ts,
            available_at=av_ts,
            strategy_name=str(led.strategy_name),
            strategy_direction=str(led.decision),  # type: ignore[arg-type]
            source_episode_key=str(led.source_episode_key or f"{led.strategy_name}_{dec_ts.isoformat()}"),
            ml_decision=ml_res,
            contract=None,  # Historical intraday options chain & bid/ask unavailable
            spot_context=SpotContextInput(spot_price=24000.0, data_quality_status="VALID"),
        )
        ev = evaluate_risk_decision(db, req, persist=True, cfg_override=cfg, cfg_hash_override=cfg_hash)
        if ev["risk_decision"] == "RISK_APPROVED":
            approved_cnt += 1
        else:
            rejected_cnt += 1
            if "UNAVAILABLE_OPTIONS_CHAIN_CONTRACT" in ev["rejection_reasons"]:
                dq_rejected_cnt += 1
            for r in ev["rejection_reasons"]:
                reason_counts[str(r)] += 1

    _, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    dur = round(time.perf_counter() - t0, 3)
    peak_mb = round(peak_mem / (1024 * 1024), 2)

    summary = {
        "job_uid": job_uid,
        "category": "HISTORICAL_DATA_ELIGIBILITY",
        "total_evaluated": len(led_rows),
        "approved_count": approved_cnt,
        "rejected_count": rejected_cnt,
        "data_quality_rejected_count": dq_rejected_cnt,
        "rejection_reasons": dict(reason_counts),
        "duration_sec": dur,
        "peak_memory_mb": peak_mb,
        "limitations": [
            "Historical intraday option quotes, bid-ask spreads, and verified historical lot sizes are unavailable.",
            "No options P&L fabricated from spot returns.",
        ],
        "research_only": True,
        "execution_authorized": False,
    }
    job.status = "COMPLETED"
    job.total_evaluated = len(led_rows)
    job.approved_count = approved_cnt
    job.rejected_count = rejected_cnt
    job.data_quality_rejected_count = dq_rejected_cnt
    job.duration_sec = dur
    job.peak_memory_mb = peak_mb
    job.summary_json = summary
    job.completed_at = datetime.now(timezone.utc)
    db.add(
        RiskAuditReport(
            report_uid=f"raudit_{uuid.uuid4().hex[:12]}",
            mode="HISTORICAL_DATA_ELIGIBILITY",
            config_version=cfg.version,
            report_json=summary,
        )
    )
    db.commit()
    return summary
