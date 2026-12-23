from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.instrument import Instrument
from app.models.strategies import StrategyDecisionLedger
from app.services.live_data.feature_updates import compute_incremental_live_features
from app.services.live_data.strategy_updates import _evaluate_original_strategy_window
from app.services.ml.configuration import load_ml_config
from app.services.ml.inference import evaluate_frozen_research_decision
from app.services.ml.point_in_time import assemble_point_in_time_dataset


def run_historical_vs_live_parity_audit(
    db: Session,
    *,
    sample_count: int = 100,
) -> dict[str, Any]:
    """
    Independent parity audit over >= 100 development-period timestamps (<= 2026-11-09).
    - Live feature path runs independently via bounded causal `compute_incremental_live_features`
      (NEVER receives historical reference dataframes).
    - Compares all 99 features, strategy direction/name/rejection reasons, and raw/calibrated
      model predictions (max_abs_diff <= 1e-6).
    - Fails parity if scored_count < sample_count or any prediction is missing.
    """
    cutoff_dev = datetime(2026, 11, 9, 10, 0, tzinfo=timezone.utc)
    ledger_rows = list(
        db.execute(
            select(StrategyDecisionLedger)
            .where(
                StrategyDecisionLedger.underlying == "NIFTY",
                StrategyDecisionLedger.timeframe == "5m",
                StrategyDecisionLedger.research_profile == "SPOT_RESEARCH_BASELINE",
                StrategyDecisionLedger.strategy_version == "1.0.3",
                StrategyDecisionLedger.dataset_version == "pg_strat_41fa91b6913b",
                StrategyDecisionLedger.decision_timestamp <= cutoff_dev,
                StrategyDecisionLedger.decision.in_(("BUY_CE", "BUY_PE")),
                func.extract("hour", StrategyDecisionLedger.decision_timestamp) >= 5,
            )
            .order_by(StrategyDecisionLedger.decision_timestamp.desc())
            .limit(sample_count * 2)
        )
        .scalars()
        .all()
    )
    target_ledgers = list(reversed(ledger_rows))[:sample_count]
    if len(target_ledgers) < sample_count:
        return {
            "evaluated_count": len(target_ledgers),
            "scored_count": 0,
            "parity_passed": False,
            "reason": f"INSUFFICIENT_DEVELOPMENT_TIMESTAMPS:{len(target_ledgers)}<{sample_count}",
        }

    cfg = load_ml_config()
    horizon = next((h for h in cfg.forecast_horizons if h.name == "15m"), cfg.forecast_horizons[0])
    target_ts_set = {r.decision_timestamp for r in target_ledgers}
    hist_df, _ = assemble_point_in_time_dataset(
        db=db,
        config=cfg,
        research_profile="SPOT_RESEARCH_BASELINE",
        horizon=horizon,
        target_timestamps=target_ts_set,
    )
    hist_by_ts = {}
    if not hist_df.empty:
        for _, row in hist_df.iterrows():
            hist_by_ts[row["decision_timestamp"].to_pydatetime()] = row

    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one()
    meta_cols = {"decision_timestamp", "available_at", "max_source_available_at", "session_date_ist", "spot_close"}

    evaluated = 0
    scored = 0
    max_feature_diff = 0.0
    max_optional_missing = 0
    total_optional_missing = 0
    feature_mismatches: list[dict[str, Any]] = []
    strategy_mismatches: list[dict[str, Any]] = []
    max_raw_diff = 0.0
    max_cal_diff = 0.0
    pred_mismatches: list[dict[str, Any]] = []
    missing_predictions = 0

    for led in target_ledgers:
        ts = led.decision_timestamp if led.decision_timestamp.tzinfo else led.decision_timestamp.replace(tzinfo=timezone.utc)
        if ts not in hist_by_ts:
            feature_mismatches.append({"timestamp": ts.isoformat(), "reason": "MISSING_IN_HIST_REF"})
            continue
        eval_time = ts + timedelta(minutes=5)
        evaluated += 1

        # 1. Independent live-path 99-feature generation (NO historical dataframe passed)
        live_feat = compute_incremental_live_features(
            db,
            candle_timestamp=ts,
            as_of_timestamp=eval_time,
            max_staleness_seconds=10**9,
            live_upstream_mode=False,
            bypass_safety_gate_for_test=True,
        )
        if live_feat.get("status") != "READY" or live_feat.get("feature_count") != 99:
            feature_mismatches.append({"timestamp": ts.isoformat(), "reason": live_feat.get("reason")})
            continue
        opt_cnt = int(live_feat.get("optional_missing_count", 0))
        max_optional_missing = max(max_optional_missing, opt_cnt)
        total_optional_missing += opt_cnt

        hist_row = hist_by_ts[ts]
        for fname, lval in live_feat["feature_vector"].items():
            hval = hist_row[fname]
            if lval is None and (hval is None or hval != hval):
                continue
            if lval is None or hval is None or hval != hval:
                feature_mismatches.append({"timestamp": ts.isoformat(), "feature": fname, "reason": "NULL_MISMATCH"})
                continue
            diff = abs(float(lval) - float(hval))
            max_feature_diff = max(max_feature_diff, diff)
            if diff > 1e-6:
                feature_mismatches.append({"timestamp": ts.isoformat(), "feature": fname, "diff": diff})

        # 2. Strategy parity (direction, strategy_name, rejection_reasons)
        live_rec, _ = _evaluate_original_strategy_window(db, inst=inst, target_ts=ts, eval_time=eval_time)
        hist_rejs = list(led.rejection_reasons_json or [])
        if (
            live_rec is None
            or live_rec.decision != led.decision
            or live_rec.strategy_name != led.strategy_name
            or list(live_rec.rejection_reasons) != hist_rejs
        ):
            strategy_mismatches.append(
                {
                    "timestamp": ts.isoformat(),
                    "hist_decision": led.decision,
                    "live_decision": live_rec.decision if live_rec else None,
                    "hist_strategy": led.strategy_name,
                    "live_strategy": live_rec.strategy_name if live_rec else None,
                    "hist_rejections": hist_rejs,
                    "live_rejections": list(live_rec.rejection_reasons) if live_rec else None,
                }
            )

        # 3. Raw & calibrated prediction parity
        hist_vec = {
            c: (None if (hist_row[c] is None or hist_row[c] != hist_row[c]) else float(hist_row[c]))
            for c in hist_df.columns
            if c not in meta_cols
        }
        hist_ml = evaluate_frozen_research_decision(
            decision_timestamp=ts,
            available_at=eval_time,
            feature_vector=hist_vec,
            strategy_direction=led.decision,
            inference_time=eval_time,
            horizon_minutes=15,
            authoritative=True,
            mode="HISTORICAL_REPLAY",
            strategy_name=led.strategy_name,
        )
        live_ml = evaluate_frozen_research_decision(
            decision_timestamp=ts,
            available_at=eval_time,
            feature_vector=live_feat["feature_vector"],
            strategy_direction=live_rec.decision if live_rec else "NO_TRADE",
            inference_time=eval_time,
            horizon_minutes=15,
            authoritative=True,
            mode="LIVE_SHADOW",
            strategy_name=live_rec.strategy_name if live_rec else None,
        )
        if (
            hist_ml.get("raw_movement_score") is None
            or hist_ml.get("calibrated_movement_probability") is None
            or live_ml.get("raw_movement_score") is None
            or live_ml.get("calibrated_movement_probability") is None
        ):
            missing_predictions += 1
            pred_mismatches.append({"timestamp": ts.isoformat(), "reason": "MISSING_PREDICTION"})
            continue

        scored += 1
        r_diff = abs(float(hist_ml["raw_movement_score"]) - float(live_ml["raw_movement_score"]))
        c_diff = abs(
            float(hist_ml["calibrated_movement_probability"]) - float(live_ml["calibrated_movement_probability"])
        )
        max_raw_diff = max(max_raw_diff, r_diff)
        max_cal_diff = max(max_cal_diff, c_diff)
        if r_diff > 1e-6 or c_diff > 1e-6:
            pred_mismatches.append({"timestamp": ts.isoformat(), "raw_diff": r_diff, "cal_diff": c_diff})

    parity_ok = (
        evaluated >= sample_count
        and scored >= sample_count
        and missing_predictions == 0
        and max_feature_diff <= 1e-6
        and len(feature_mismatches) == 0
        and len(strategy_mismatches) == 0
        and max_raw_diff <= 1e-6
        and max_cal_diff <= 1e-6
        and len(pred_mismatches) == 0
    )
    return {
        "evaluated_count": evaluated,
        "scored_count": scored,
        "target_count": sample_count,
        "missing_predictions_count": missing_predictions,
        "max_feature_diff": round(max_feature_diff, 12),
        "optional_missing_total": total_optional_missing,
        "optional_missing_max_per_row": max_optional_missing,
        "feature_mismatches_count": len(feature_mismatches),
        "feature_mismatches_sample": feature_mismatches[:5],
        "strategy_mismatches_count": len(strategy_mismatches),
        "strategy_mismatches_sample": strategy_mismatches[:5],
        "max_raw_score_diff": round(max_raw_diff, 12),
        "max_calibrated_prob_diff": round(max_cal_diff, 12),
        "prediction_mismatches_count": len(pred_mismatches),
        "parity_passed": parity_ok,
    }
