import hashlib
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

from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.risk import RiskAuditReport, RiskReplayJob
from app.models.strategies import StrategyDecisionLedger
from app.services.ml.frozen_policy import load_frozen_research_policy, verify_frozen_policy_artifacts
from app.services.ml.inference import load_portable_artifact
from app.services.risk.configuration import load_risk_config
from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.schemas import RiskEvaluationRequest, SpotContextInput

META_DATASET_DIR = Path("/data/ml_root/ml_exports/meta_dataset_v1.0.1")
DEV_SPLITS = ("train.parquet", "validation.parquet", "calibration.parquet")


def _verify_meta_dataset_checksums(ds_dir: Path) -> None:
    chk = ds_dir / "checksums.sha256"
    if not chk.exists():
        raise FileNotFoundError(f"Missing {chk}")
    for ln in chk.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        exp_h, rel = ln.split(maxsplit=1)
        f_path = ds_dir / rel.strip()
        actual_h = hashlib.sha256(f_path.read_bytes()).hexdigest()
        if actual_h != exp_h:
            raise ValueError(f"Dataset checksum mismatch for {rel}: {actual_h} != {exp_h}")


def run_historical_risk_replay(
    db: Session,
    *,
    batch_size: int = 500,
    max_rows: int | None = None,
    account_uid: str = "SIM_HISTORICAL_REPLAY",
) -> dict[str, Any]:
    """
    Run bounded-memory historical risk eligibility evaluation across the entire eligible
    development dataset (train, validation, calibration — excluding independent holdout).
    - Verifies dataset & artifact checksums before scoring.
    - Uses real MarketCandle 5m close spot prices and StrategyDecisionLedger records.
    - Isolates replay from current operational account P&L and kill-switch state.
    - Persists FAILED job status on any exception.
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

    try:
        policy = load_frozen_research_policy()
        ok_art, art_reasons = verify_frozen_policy_artifacts(policy)
        if not ok_art:
            raise RuntimeError(f"Frozen artifact verification failed: {art_reasons}")
        _verify_meta_dataset_checksums(META_DATASET_DIR)

        pin = cfg.frozen_ml_pin
        cand = policy["primary_candidate"]
        raw_est = load_portable_artifact(Path(cand["raw_artifact_path"]))
        canon_cols = json.loads(Path(cand["feature_schema_path"]).read_text(encoding="utf-8"))["feature_list"]

        inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
        spot_map: dict[datetime, float] = {}
        if inst is not None:
            candle_rows = db.execute(
                select(MarketCandle.timestamp, MarketCandle.close)
                .where(
                    MarketCandle.instrument_id == inst.id,
                    MarketCandle.timeframe == "5m",
                    MarketCandle.quality_status == "VALID",
                )
            ).all()
            for ts, cl in candle_rows:
                tk = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
                spot_map[tk] = float(cl)

        reason_counts: Counter[str] = Counter()
        total_eval = 0
        approved_cnt = 0
        rejected_cnt = 0
        dq_rejected_cnt = 0
        missing_ledger_cnt = 0
        missing_spot_cnt = 0
        ml_filtered_cnt = 0

        for split_name in DEV_SPLITS:
            df = pd.read_parquet(META_DATASET_DIR / split_name)
            if max_rows is not None and total_eval >= max_rows:
                break
            for start in range(0, len(df), batch_size):
                if max_rows is not None and total_eval >= max_rows:
                    break
                chunk = df.iloc[start : start + batch_size]
                if max_rows is not None:
                    chunk = chunk.iloc[: max(0, max_rows - total_eval)]
                probs = raw_est.predict_proba(chunk[canon_cols])[:, 1]

                ts_list = [
                    (pd.Timestamp(x).to_pydatetime().replace(tzinfo=timezone.utc) if pd.Timestamp(x).tzinfo is None else pd.Timestamp(x).to_pydatetime())
                    for x in chunk["decision_timestamp"]
                ]
                led_rows = db.execute(
                    select(StrategyDecisionLedger)
                    .where(
                        StrategyDecisionLedger.underlying == "NIFTY",
                        StrategyDecisionLedger.timeframe == "5m",
                        StrategyDecisionLedger.research_profile == "SPOT_RESEARCH_BASELINE",
                        StrategyDecisionLedger.strategy_version == "1.0.3",
                        StrategyDecisionLedger.dataset_version == "pg_strat_41fa91b6913b",
                        StrategyDecisionLedger.decision_timestamp.in_(ts_list),
                    )
                ).scalars().all()
                led_by_ts = {
                    (l.decision_timestamp if l.decision_timestamp.tzinfo else l.decision_timestamp.replace(tzinfo=timezone.utc)): l
                    for l in led_rows
                }

                for idx, (_, r) in enumerate(chunk.iterrows()):
                    dec_ts = ts_list[idx]
                    av_ts = dec_ts + timedelta(minutes=5)
                    raw_score = float(probs[idx])
                    led = led_by_ts.get(dec_ts)
                    spot_px = spot_map.get(dec_ts)

                    if led is None:
                        missing_ledger_cnt += 1
                    if spot_px is None:
                        missing_spot_cnt += 1

                    ml_rej: list[str] = []
                    if led is None:
                        ml_dec_str = "REJECTED"
                        ml_rej.append("MISSING_AUTHORITATIVE_STRATEGY_LEDGER")
                    else:
                        led_avail = led.available_at if led.available_at.tzinfo else led.available_at.replace(tzinfo=timezone.utc)
                        if led_avail > av_ts:
                            ml_dec_str = "REJECTED"
                            ml_rej.append("STRATEGY_LEDGER_FUTURE_AVAILABLE")
                        elif raw_score >= pin.raw_threshold:
                            ml_dec_str = "ALLOW_RESEARCH_SIGNAL"
                        else:
                            ml_dec_str = "FILTERED_OUT"
                            ml_rej.append("RAW_MOVEMENT_SCORE_BELOW_THRESHOLD")
                            ml_filtered_cnt += 1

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
                        strategy_name=str(led.strategy_name) if led else "MISSING_LEDGER",
                        strategy_direction=str(led.decision) if led else "NO_TRADE",  # type: ignore[arg-type]
                        source_episode_key=str(led.source_episode_key) if (led and led.source_episode_key) else f"MISSING_EP_{dec_ts.isoformat()}",
                        ml_decision=ml_res,
                        contract=None,
                        spot_context=SpotContextInput(spot_price=spot_px, data_quality_status="VALID") if spot_px else None,
                    )
                    ev = evaluate_risk_decision(db, req, persist=True, cfg_override=cfg, cfg_hash_override=cfg_hash)
                    total_eval += 1
                    if ev["risk_decision"] == "RISK_APPROVED":
                        approved_cnt += 1
                    else:
                        rejected_cnt += 1
                        if "UNAVAILABLE_OPTIONS_CHAIN_CONTRACT" in ev["rejection_reasons"]:
                            dq_rejected_cnt += 1
                        for reason in ev["rejection_reasons"]:
                            reason_counts[str(reason)] += 1

        _, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        dur = round(time.perf_counter() - t0, 3)
        peak_mb = round(peak_mem / (1024 * 1024), 2)

        summary = {
            "job_uid": job_uid,
            "category": "HISTORICAL_DATA_ELIGIBILITY",
            "splits_evaluated": list(DEV_SPLITS),
            "batch_size": batch_size,
            "total_evaluated": total_eval,
            "approved_count": approved_cnt,
            "rejected_count": rejected_cnt,
            "data_quality_rejected_count": dq_rejected_cnt,
            "missing_ledger_count": missing_ledger_cnt,
            "missing_spot_count": missing_spot_cnt,
            "ml_filtered_count": ml_filtered_cnt,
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
        job.total_evaluated = total_eval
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
    except Exception as exc:
        if tracemalloc.is_tracing():
            tracemalloc.stop()
        db.rollback()
        job_fail = db.execute(select(RiskReplayJob).where(RiskReplayJob.job_uid == job_uid)).scalar_one_or_none()
        if job_fail is not None:
            job_fail.status = "FAILED"
            job_fail.summary_json = {"error": f"{type(exc).__name__}: {exc}"}
            job_fail.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
