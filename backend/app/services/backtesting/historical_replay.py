import hashlib
import json
import time
import tracemalloc
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.backtesting import BacktestRun
from app.models.strategies import StrategyDecisionLedger
from app.services.backtesting.configuration import BacktestConfig
from app.services.backtesting.data_loader import check_historical_execution_data_readiness
from app.services.backtesting.point_in_time import HOLDOUT_CUTOFF_DATE_IST
from app.services.ml.frozen_policy import load_frozen_research_policy, verify_frozen_policy_artifacts
from app.services.ml.inference import load_portable_artifact

META_DATASET_DIR = Path("/data/ml_root/ml_exports/meta_dataset_v1.0.1")
DEV_SPLITS = ("train.parquet", "validation.parquet", "calibration.parquet")
IST = ZoneInfo("Asia/Kolkata")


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


def run_backtest_eligibility_replay(
    db: Session,
    *,
    cfg: BacktestConfig,
    bt_run: BacktestRun | None = None,
    start_date_ist: date | None = None,
    end_date_ist: date | None = None,
    batch_size: int = 500,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """
    Bounded-memory Phase 13.1 historical eligibility replay:
      - Verifies dataset & artifact checksums before reading/scoring.
      - Enforces start_date_ist/end_date_ist and <= 2026-11-09 holdout exclusion BEFORE scoring.
      - Reports train, validation, and calibration separately.
      - Supports cooperative cancellation via bt_run.cancellation_requested.
    """
    if end_date_ist is not None and end_date_ist > HOLDOUT_CUTOFF_DATE_IST:
        raise ValueError(f"end_date_ist {end_date_ist} crosses independent holdout cutoff {HOLDOUT_CUTOFF_DATE_IST}")

    t0 = time.perf_counter()
    tracemalloc.start()

    readiness = check_historical_execution_data_readiness(db)
    policy = load_frozen_research_policy()
    ok_art, art_reasons = verify_frozen_policy_artifacts(policy)
    if not ok_art:
        raise RuntimeError(f"Frozen artifact verification failed: {art_reasons}")
    _verify_meta_dataset_checksums(META_DATASET_DIR)

    cand = policy["primary_candidate"]
    raw_est = load_portable_artifact(Path(cand["raw_artifact_path"]))
    canon_cols = json.loads(Path(cand["feature_schema_path"]).read_text(encoding="utf-8"))["feature_list"]

    total_eval = 0
    strat_rej = 0
    ml_rej = 0
    risk_rej = 0
    missing_contract_cnt = 0
    ts_violations = 0
    cancelled = False
    reason_counts: Counter[str] = Counter()
    split_breakdown: dict[str, dict[str, int]] = {}

    for split_name in DEV_SPLITS:
        if cancelled or (max_rows is not None and total_eval >= max_rows):
            break
        df = pd.read_parquet(META_DATASET_DIR / split_name)
        ts_ist_dates = pd.to_datetime(df["decision_timestamp"], utc=True).dt.tz_convert(IST).dt.date
        mask = ts_ist_dates <= HOLDOUT_CUTOFF_DATE_IST
        if start_date_ist is not None:
            mask &= ts_ist_dates >= start_date_ist
        if end_date_ist is not None:
            mask &= ts_ist_dates <= end_date_ist
        df = df[mask]

        s_eval, s_strat_rej, s_ml_rej = 0, 0, 0
        for start in range(0, len(df), batch_size):
            if bt_run is not None:
                db.refresh(bt_run)
                if bt_run.cancellation_requested:
                    cancelled = True
                    break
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
                select(StrategyDecisionLedger).where(
                    StrategyDecisionLedger.underlying == "NIFTY",
                    StrategyDecisionLedger.timeframe == "5m",
                    StrategyDecisionLedger.research_profile == cfg.research_profile,
                    StrategyDecisionLedger.strategy_version == cfg.strategy_version,
                    StrategyDecisionLedger.dataset_version == "pg_strat_41fa91b6913b",
                    StrategyDecisionLedger.decision_timestamp.in_(ts_list),
                )
            ).scalars().all()
            led_by_ts = {
                (l.decision_timestamp if l.decision_timestamp.tzinfo else l.decision_timestamp.replace(tzinfo=timezone.utc)): l
                for l in led_rows
            }

            for idx, _ in enumerate(chunk.iterrows()):
                dec_ts = ts_list[idx]
                av_ts = dec_ts + timedelta(minutes=5)
                led = led_by_ts.get(dec_ts)
                if led is None or led.decision not in ("BUY_CE", "BUY_PE"):
                    strat_rej += 1
                    s_strat_rej += 1
                    reason_counts["STRATEGY_NO_TRADE_OR_MISSING"] += 1
                else:
                    led_av = led.available_at if led.available_at.tzinfo else led.available_at.replace(tzinfo=timezone.utc)
                    if led_av > av_ts:
                        ts_violations += 1
                        reason_counts["STRATEGY_LEDGER_FUTURE_AVAILABLE"] += 1
                if float(probs[idx]) < cfg.frozen_ml_raw_threshold:
                    ml_rej += 1
                    s_ml_rej += 1
                    reason_counts["ML_RAW_SCORE_BELOW_THRESHOLD"] += 1
                missing_contract_cnt += 1
                risk_rej += 1
                reason_counts["UNAVAILABLE_EXECUTABLE_INTRADAY_OPTION_QUOTES"] += 1
                total_eval += 1
                s_eval += 1

            if bt_run is not None:
                bt_run.processed_rows = total_eval
                db.commit()

        split_breakdown[split_name] = {
            "opportunities_evaluated": s_eval,
            "strategy_rejections": s_strat_rej,
            "ml_rejections": s_ml_rej,
            "risk_rejections": s_eval,
        }

    _, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    dur = round(time.perf_counter() - t0, 3)
    peak_mb = round(peak_mem / (1024 * 1024), 2)

    return {
        "cancelled": cancelled,
        "historical_backtest_status": readiness["historical_backtest_status"],
        "options_profitability_claimed": False,
        "readiness": readiness,
        "split_breakdown": split_breakdown,
        "opportunities_evaluated": total_eval,
        "strategy_rejections": strat_rej,
        "ml_rejections": ml_rej,
        "risk_rejections": risk_rej,
        "missing_contract_and_quote_count": missing_contract_cnt,
        "genuine_execution_coverage": 0,
        "timestamp_violations": ts_violations,
        "rejection_reasons": dict(reason_counts),
        "duration_sec": dur,
        "peak_memory_mb": peak_mb,
    }
