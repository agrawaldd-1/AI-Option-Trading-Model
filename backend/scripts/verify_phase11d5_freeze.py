import hashlib
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.ml import MLModelEvaluation, ModelVersion
from app.services.ml.combined_research import select_retained_candidate
from app.services.ml.frozen_policy import (
    check_independent_holdout_readiness,
    load_frozen_research_policy,
    verify_frozen_policy_artifacts,
)
from app.services.ml.inference import evaluate_frozen_research_decision, load_portable_artifact

RESULTS_ZIP = Path("/data/ml_root/nifty_ml_11d3_11d4_research_results.zip")
EXPECTED_RESULTS_ZIP_SHA256 = "371a9f4bf2aafb718fb1e198385d1036b339ceae9e89faba52cb71f8d63cb433"
META_DATASET_DIR = Path("/data/ml_root/ml_exports/meta_dataset_v1.0.1")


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


def main() -> None:
    if not RESULTS_ZIP.exists():
        raise FileNotFoundError(f"Missing {RESULTS_ZIP}")
    actual_sha = hashlib.sha256(RESULTS_ZIP.read_bytes()).hexdigest()
    if actual_sha != EXPECTED_RESULTS_ZIP_SHA256:
        raise ValueError(f"SHA-256 mismatch: {actual_sha} != {EXPECTED_RESULTS_ZIP_SHA256}")

    zf = zipfile.ZipFile(RESULTS_ZIP)
    comp = pd.read_csv(io.BytesIO(zf.read("candidate_comparison_report.csv")))
    pred = pd.read_parquet(io.BytesIO(zf.read("matched_row_predictions.parquet")))
    prov = json.loads(zf.read("provenance.json"))

    for _, row in comp.iterrows():
        f = pred[pred["eval_fold"] == row["eval_fold"]]
        cov_tag = "cov" + str(int(round(row["target_coverage"] * 100)))
        col = "sel_strategy_alone" if row["policy"] == "strategy_alone" else f"sel_{row['policy']}_{cov_tag}"
        sel = f[col].to_numpy(dtype=bool)
        y_true = (f["meta_outcome_multiclass"] == "CORRECT_DIRECTION").to_numpy(dtype=int)
        dir_ret = f["direction_adjusted_forward_return"].to_numpy(dtype=float)
        assert int(sel.sum()) == int(row["selected_count"])
        assert abs(float(sel.mean()) - float(row["actual_coverage"])) < 1e-4
        prec = float(y_true[sel].mean()) if sel.sum() > 0 else 0.0
        assert abs(prec - float(row["correct_dir_precision"])) < 1e-4
        opp_ret = float(np.where(sel, dir_ret, 0.0).mean())
        assert abs(opp_ret - float(row["per_eligible_opp_dir_adj_return"])) < 1e-6

    retained = select_retained_candidate(comp)
    assert retained["retained_candidate"] == "full_99_baseline_control_binary_lr"

    policy = load_frozen_research_policy()
    ok_art, art_reasons = verify_frozen_policy_artifacts(policy)
    if not ok_art:
        raise RuntimeError(f"Artifact verification failed: {art_reasons}")

    _verify_meta_dataset_checksums(META_DATASET_DIR)

    cand = policy["primary_candidate"]
    raw_est = load_portable_artifact(Path(cand["raw_artifact_path"]))
    cal_est = load_portable_artifact(Path(cand["calibrated_artifact_path"]))
    canon_cols = json.loads(Path(cand["feature_schema_path"]).read_text(encoding="utf-8"))["feature_list"]

    # Independently recompute the frozen 30% threshold from exact pinned raw model + checksummed validation.parquet
    val_all = pd.read_parquet(META_DATASET_DIR / "validation.parquet")
    raw_all = raw_est.predict_proba(val_all[canon_cols])[:, 1]
    recomputed_threshold = float(np.quantile(raw_all, float(policy["operating_point"]["quantile"])))
    frozen_threshold = float(policy["operating_point"]["threshold_value"])
    threshold_abs_diff = abs(recomputed_threshold - frozen_threshold)
    assert threshold_abs_diff < 1e-12, f"Threshold mismatch: {recomputed_threshold} vs {frozen_threshold}"

    # Verify raw inference parity, calibrated inference parity, and raw-vs-calibrated separation
    val_df = val_all.dropna(subset=canon_cols).head(10)
    X_val = val_df[canon_cols]
    raw_p_batch = raw_est.predict_proba(X_val)[:, 1]
    cal_p_batch = cal_est.predict_proba(X_val)[:, 1]

    max_raw_err = 0.0
    max_cal_err = 0.0
    max_raw_vs_cal_diff = 0.0
    parity_rows = 0
    for idx, (_, r) in enumerate(val_df.iterrows()):
        dec_ts = pd.Timestamp(r["decision_timestamp"]).to_pydatetime()
        av_ts = dec_ts + pd.Timedelta(minutes=5)
        fvec = {c: float(r[c]) for c in canon_cols}
        res = evaluate_frozen_research_decision(
            decision_timestamp=dec_ts,
            available_at=av_ts,
            feature_vector=fvec,
            strategy_direction=str(r["decision"]),
            horizon_minutes=15,
        )
        assert res["decision"] in ("ALLOW_RESEARCH_SIGNAL", "FILTERED_OUT")
        assert res["execution_authorized"] is False
        max_raw_err = max(max_raw_err, abs(res["raw_movement_score"] - float(raw_p_batch[idx])))
        max_cal_err = max(max_cal_err, abs(res["calibrated_movement_probability"] - float(cal_p_batch[idx])))
        max_raw_vs_cal_diff = max(
            max_raw_vs_cal_diff,
            abs(res["raw_movement_score"] - res["calibrated_movement_probability"]),
        )
        parity_rows += 1

    db = SessionLocal()
    try:
        holdout = check_independent_holdout_readiness(db, policy)
        primary = db.execute(
            select(ModelVersion).where(ModelVersion.model_uid == cand["model_uid"]).limit(1)
        ).scalar_one()
        ev = db.execute(
            select(MLModelEvaluation)
            .where(MLModelEvaluation.model_id == primary.id, MLModelEvaluation.split_name == "freeze_11d5")
            .limit(1)
        ).scalar_one_or_none()
        metrics_payload = {
            "policy_version": policy["policy_version"],
            "retained_candidate": retained["retained_candidate"],
            "retention_reason": retained["reason"],
            "research_results_zip_sha256": actual_sha,
            "reconciled_comparison_rows": int(len(comp)),
            "matched_prediction_rows": int(len(pred)),
            "recomputed_threshold_value": recomputed_threshold,
            "frozen_threshold_value": frozen_threshold,
            "threshold_recompute_abs_diff": threshold_abs_diff,
            "operating_point": policy["operating_point"],
            "parity_fixtures_checked": parity_rows,
            "max_raw_inference_abs_error": round(max_raw_err, 8),
            "max_calibrated_inference_abs_error": round(max_cal_err, 8),
            "max_raw_vs_calibrated_score_diff": round(max_raw_vs_cal_diff, 8),
            "holdout_readiness": holdout,
            "provenance_status": prov.get("status"),
        }
        if ev is None:
            ev = MLModelEvaluation(
                model_id=primary.id,
                split_name="freeze_11d5",
                metrics_json=metrics_payload,
            )
            db.add(ev)
        else:
            ev.metrics_json = metrics_payload
        db.commit()
        print("PHASE 11D.5 FREEZE VERIFICATION COMPLETE:")
        print(json.dumps(metrics_payload, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
