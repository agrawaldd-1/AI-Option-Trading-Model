import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import delete, select

from app.db.session import SessionLocal
from app.models.ml import MLModelEvaluation, ModelVersion
from app.services.ml.configuration import load_ml_config
from app.services.ml.inference import predict_research_probabilities
from app.services.ml.integration import evaluate_strategy_with_ml_oof
from app.services.ml.point_in_time import assemble_point_in_time_dataset


def main() -> None:
    oof99_path = Path("/tmp/oof_99_baseline_binary.parquet")
    fix_path = Path("/tmp/inference_parity_fixtures.json")
    cand_zip_path = Path("/tmp/nifty_ml_11b11_research_candidates.zip")
    ledger_path = Path("/data/ml_root/ml_exports/strategy_decision_ledger_v1.0.3.parquet")

    assert hashlib.sha256(oof99_path.read_bytes()).hexdigest() == "4bacce30243c014c4bef19f79b82a4e1a7722dff68e39da42fc39ddf322b36ab"
    assert hashlib.sha256(fix_path.read_bytes()).hexdigest() == "0fc9edb15cf3cd1fa55562fb468c855cd62c6c609c6378a1decb2cfba2de4873"

    fixtures = json.loads(fix_path.read_text())
    db = SessionLocal()
    try:
        # 1. Model-loading parity on all 10 Colab fixtures
        parity_errors = []
        for i, fx in enumerate(fixtures):
            dec_ts = datetime.fromisoformat(fx["decision_timestamp"])
            av_ts = datetime.fromisoformat(fx["available_at"])
            res = predict_research_probabilities(
                db=db,
                horizon_minutes=15,
                decision_timestamp=dec_ts,
                available_at=av_ts,
                inference_time=av_ts,
                feature_vector=fx["features"],
            )
            assert res["model_status"] == "RESEARCH_CANDIDATE", res
            err = abs(float(res["probability_move"]) - float(fx["expected_p_move_binary"]))
            parity_errors.append(
                {
                    "fixture_idx": i,
                    "decision_timestamp": fx["decision_timestamp"],
                    "expected_p_move": round(float(fx["expected_p_move_binary"]), 6),
                    "actual_p_move": float(res["probability_move"]),
                    "abs_error": round(err, 9),
                }
            )
            assert err <= 1e-5, f"Parity error too large on fixture {i}: {err}"

        max_model_err = max(x["abs_error"] for x in parity_errors)
        print("MODEL_PARITY_MAX_ABS_ERROR:", max_model_err)

        # 2. Feature-generation parity from PostgreSQL via shared causal assembly path
        cfg = load_ml_config()
        horizon = next(h for h in cfg.forecast_horizons if h.name == "15m")
        fix_ts_set = {datetime.fromisoformat(fx["decision_timestamp"]) for fx in fixtures}
        # Also include 5 development-session timestamps from train.parquet
        tr_sample = pd.read_parquet("/data/ml_root/ml_exports/dataset_v1.1.1/15m/spot_directional_737715a0/train.parquet").iloc[::10000].head(5)
        dev_ts_set = {t.to_pydatetime() for t in tr_sample["decision_timestamp"]}
        all_target_ts = fix_ts_set | dev_ts_set

        recon_df, _ = assemble_point_in_time_dataset(
            db=db,
            config=cfg,
            research_profile="SPOT_RESEARCH_BASELINE",
            horizon=horizon,
            target_timestamps=all_target_ts,
        )
        assert len(recon_df) == len(all_target_ts), f"Expected {len(all_target_ts)} reconstructed rows, got {len(recon_df)}"

        feat_cols_99 = list(fixtures[0]["features"].keys())
        max_feat_diff = 0.0
        for fx in fixtures:
            ts = pd.Timestamp(fx["decision_timestamp"])
            r_row = recon_df[recon_df["decision_timestamp"] == ts].iloc[0]
            for c in feat_cols_99:
                exp_v = fx["features"][c]
                act_v = None if pd.isna(r_row[c]) else float(r_row[c])
                if exp_v is None or act_v is None:
                    assert exp_v is None and act_v is None, f"Null mismatch {c} at {ts}: {exp_v} vs {act_v}"
                else:
                    d = abs(exp_v - act_v)
                    max_feat_diff = max(max_feat_diff, d)
                    assert d <= 1e-6, f"Feature mismatch {c} at {ts}: {exp_v} vs {act_v}"
        print("FEATURE_PARITY_MAX_ABS_DIFF:", max_feat_diff, "reconstructed_rows=", len(recon_df))

        # 3. OOF Strategy Validation (99-feat primary + 148-feat challenger + 48-feat benchmark)
        oof99 = pd.read_parquet(oof99_path)
        with zipfile.ZipFile(cand_zip_path) as zf:
            with zf.open("oof_movement_predictions.parquet") as f:
                oof_other = pd.read_parquet(f)
        oof_all = pd.concat([oof99, oof_other[["fold", "candidate", "decision_timestamp", "movement_label", "forward_return", "oof_p_move_binary"]]], ignore_index=True)

        ledger_df = pd.read_parquet(ledger_path)
        joined_count = len(oof99.merge(ledger_df, on="decision_timestamp", how="inner"))
        print("OOF_99_LEDGER_JOIN_COVERAGE:", joined_count, "/", len(oof99))

        strat_results = evaluate_strategy_with_ml_oof(
            oof_df=oof_all,
            ledger_df=ledger_df,
            score_col="oof_p_move_binary",
            quantile_threshold=0.70,
            eval_fold=3,
        )
        print("OOF_STRATEGY_COMPARISON:")
        print(json.dumps(strat_results, indent=2))

        # 4. Persist parity_11c2 and oof_strat_11c2 evaluations in PostgreSQL
        primary_mv = db.execute(
            select(ModelVersion).where(ModelVersion.model_uid.startswith("full_99_baseline_control_binary_lr_")).limit(1)
        ).scalar_one_or_none()
        if primary_mv is not None:
            db.execute(
                delete(MLModelEvaluation).where(
                    MLModelEvaluation.model_id == primary_mv.id,
                    MLModelEvaluation.split_name.in_(("parity_11c2", "oof_strat_11c2")),
                )
            )
            db.add(
                MLModelEvaluation(
                    model_id=primary_mv.id,
                    split_name="parity_11c2",
                    metrics_json={
                        "fixture_count": len(fixtures),
                        "max_model_prob_abs_error": max_model_err,
                        "max_feature_abs_diff": max_feat_diff,
                        "reconstructed_rows": len(recon_df),
                        "parity_passed": True,
                    },
                )
            )
            db.add(
                MLModelEvaluation(
                    model_id=primary_mv.id,
                    split_name="oof_strat_11c2",
                    metrics_json={
                        "oof_99_rows": len(oof99),
                        "ledger_join_coverage": joined_count,
                        "comparisons": strat_results,
                        "options_profitability_claimed": False,
                    },
                )
            )
            db.commit()
            print("PERSISTED_EVALUATIONS_TO_POSTGRES_FOR:", primary_mv.model_uid)
    finally:
        db.close()


if __name__ == "__main__":
    main()
