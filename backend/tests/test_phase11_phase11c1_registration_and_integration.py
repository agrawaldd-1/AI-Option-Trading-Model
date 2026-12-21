import hashlib
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.db.session import engine
from app.models.ml import ModelVersion
from app.services.ml.inference import predict_research_probabilities, validate_probability_array
from app.services.ml.integration import evaluate_strategy_with_ml_oof
from app.services.ml.registry import import_research_artifact_bundle, load_portable_artifact
from app.services.ml.wrappers import MulticlassToBinaryMoveWrapper
from sqlalchemy.orm import sessionmaker


def _build_synthetic_bundle(tmp_path: Path, *, research_only: bool = True, missing_binary: bool = False) -> tuple[Path, str]:
    src = tmp_path / "bundle_src"
    X = np.array([[0.0, 0.0], [0.2, 0.1], [1.0, 1.0], [1.2, 1.1], [0.1, 0.2], [1.1, 0.9]])
    y_bin = np.array([0, 0, 1, 1, 0, 1])
    y_mc = np.array(["SIDEWAYS", "SIDEWAYS", "UP", "DOWN", "SIDEWAYS", "UP"])

    for cand_name in ("full_99_baseline_control", "compact_48_sector_enriched", "challenger_148_all_enriched"):
        cand = src / cand_name
        cand.mkdir(parents=True, exist_ok=True)

        bin_pipe = Pipeline([("sc", StandardScaler()), ("clf", LogisticRegression(random_state=42))]).fit(X, y_bin)
        bin_cal = CalibratedClassifierCV(FrozenEstimator(bin_pipe), method="sigmoid", cv=2).fit(X, y_bin)

        mc_pipe = Pipeline([("sc", StandardScaler()), ("clf", LogisticRegression(random_state=42))]).fit(X, y_mc)
        mc_wrap = MulticlassToBinaryMoveWrapper(mc_pipe)
        mc_cal = CalibratedClassifierCV(FrozenEstimator(mc_wrap), method="sigmoid", cv=2).fit(X, y_bin)

        if not (missing_binary and cand_name == "compact_48_sector_enriched"):
            joblib.dump(bin_cal, cand / "binary_movement_calibrator_sigmoid.joblib")
        joblib.dump(mc_cal, cand / "multiclass_movement_calibrator_sigmoid.joblib")

        (cand / "feature_schema.json").write_text(json.dumps({"feature_list": ["f_a", "f_b"], "n_features": 2}))
        (cand / "metrics.json").write_text(
            json.dumps(
                {
                    "validation_uncalibrated": {"binary_lr": {"movement_ap": 0.41, "binary_log_loss": 0.61}},
                    "calibration_review_calibrated": {"binary_lr": {"movement_ap": 0.42, "binary_log_loss": 0.60, "movement_ece": 0.02}},
                }
            )
        )
        (cand / "provenance.json").write_text(
            json.dumps(
                {
                    "status": "RESEARCH_ONLY" if research_only else "PRODUCTION",
                    "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
                    "dataset_uid": "dataset_v1.1.1_15m_spot_directional_737715a001",
                    "dataset_content_hash": "737715a001",
                    "model_params": {"C": 0.1},
                    "library_versions": {"python": "3.12", "sklearn": "1.6.1", "joblib": "1.5.0"},
                    "live_trading_enabled": False,
                    "execution_authorized": False,
                }
            )
        )

    chk_lines = [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(src).as_posix()}"
        for p in sorted(src.rglob("*"))
        if p.is_file() and p.name != "checksums.sha256"
    ]
    (src / "checksums.sha256").write_text("\n".join(chk_lines) + "\n")

    zip_path = tmp_path / "test_11b11_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(src).as_posix())

    sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    return zip_path, sha


def test_isolated_db_real_joblib_import_and_fail_closed_inference(tmp_path: Path) -> None:
    """Use an isolated DB connection/transaction (never touching registered models) and test real joblib artifacts."""
    conn = engine.connect()
    trans = conn.begin()
    TestSession = sessionmaker(bind=conn, autoflush=False, autocommit=False, join_transaction_mode="create_savepoint")
    db = TestSession()
    try:
        db.query(ModelVersion).delete(synchronize_session=False)
        db.flush()
        zip_path, sha = _build_synthetic_bundle(tmp_path, research_only=True)

        # Wrong SHA-256 fails closed
        with pytest.raises(ValueError, match="ZIP SHA-256 mismatch"):
            import_research_artifact_bundle(
                db=db, zip_path=zip_path, expected_zip_sha256="0" * 64, artifacts_root_dir=tmp_path / "art_bad_sha"
            )

        # Missing required artifact file fails closed instead of silently skipping
        miss_zip, miss_sha = _build_synthetic_bundle(tmp_path / "miss", missing_binary=True)
        with pytest.raises(FileNotFoundError, match="binary_movement_calibrator_sigmoid.joblib"):
            import_research_artifact_bundle(
                db=db, zip_path=miss_zip, expected_zip_sha256=miss_sha, artifacts_root_dir=tmp_path / "art_miss"
            )

        # Valid bundle imports all 6 calibrated models
        models = import_research_artifact_bundle(
            db=db, zip_path=zip_path, expected_zip_sha256=sha, artifacts_root_dir=tmp_path / "art_ok"
        )
        assert len(models) == 6
        assert all(m.approval_status == "RESEARCH_CANDIDATE" for m in models)

        # Real joblib loading of multiclass wrapper calibrator works
        mc_model = next(m for m in models if "multiclass_sum" in m.model_uid)
        loaded_mc = load_portable_artifact(Path(mc_model.artifact_path))
        mc_probs = loaded_mc.predict_proba(pd.DataFrame([{"f_a": 0.5, "f_b": 0.5}]))
        assert mc_probs.shape == (1, 2) and np.allclose(mc_probs.sum(axis=1), 1.0)

        # Inference explicitly selects full_99_baseline_control_binary_lr_ and validates timestamps/schema/provenance
        t0 = datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc)
        t_close = t0 + timedelta(minutes=5)
        res = predict_research_probabilities(
            db=db, horizon_minutes=15, decision_timestamp=t0, available_at=t_close, inference_time=t_close, feature_vector={"f_a": 0.5, "f_b": 0.5}
        )
        assert res["model_uid"].startswith("full_99_baseline_control_binary_lr_")
        assert res["decision_timestamp"] == t0.isoformat() and res["available_at"] == t_close.isoformat()
        assert res["probability_move"] is not None and 0.0 <= res["probability_move"] <= 1.0
        assert res["research_only"] is True and res["production_approved"] is False

        # Prediction before candle close must fail closed
        res_early = predict_research_probabilities(
            db=db, horizon_minutes=15, decision_timestamp=t0, available_at=t0, inference_time=t0, feature_vector={"f_a": 0.5, "f_b": 0.5}
        )
        assert res_early["model_status"] == "REJECTED" and "PREDICTION_BEFORE_CANDLE_CLOSE" in res_early["rejection_reasons"]

        # Missing timestamps fail closed
        res_no_ts = predict_research_probabilities(db=db, horizon_minutes=15, feature_vector={"f_a": 0.5, "f_b": 0.5})
        assert res_no_ts["model_status"] == "REJECTED" and "MISSING_TIMESTAMPS" in res_no_ts["rejection_reasons"]

        # Probability array validator rejects invalid shapes/sums
        ok_bad, err_bad = validate_probability_array(np.array([[0.7, 0.7]]))
        assert not ok_bad and err_bad == "PROBABILITIES_DO_NOT_SUM_TO_ONE"
    finally:
        db.close()
        trans.rollback()
        conn.close()


def test_strategy_integration_rejects_duplicates_and_learns_earlier_fold_threshold() -> None:
    t0 = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
    rows_oof, rows_led = [], []
    for i in range(30):
        ts = t0 + timedelta(minutes=5 * i)
        fold = 1 if i < 10 else (2 if i < 20 else 3)
        lbl = "UP" if (i % 10) >= 6 else "SIDEWAYS"
        rows_oof.append(
            {
                "fold": fold,
                "candidate": "full_99_baseline_control",
                "decision_timestamp": ts,
                "movement_label": lbl,
                "forward_return": 0.002 if lbl == "UP" else 0.0001,
                "oof_p_move_binary": 0.20 + 0.02 * (i % 10),
            }
        )
        rows_led.append(
            {
                "decision_timestamp": ts,
                "decision": "BUY_CE" if i % 2 == 0 else "NO_TRADE",
                "strategy_name": "ORB",
                "research_profile": "SPOT_RESEARCH_BASELINE",
                "strategy_version": "1.0.3",
            }
        )

    oof_df = pd.DataFrame(rows_oof)
    led_df = pd.DataFrame(rows_led)

    # Duplicate timestamp check
    with pytest.raises(ValueError, match="Duplicate"):
        evaluate_strategy_with_ml_oof(oof_df=pd.concat([oof_df, oof_df.iloc[:1]]), ledger_df=led_df)

    res = evaluate_strategy_with_ml_oof(oof_df=oof_df, ledger_df=led_df, quantile_threshold=0.70, eval_fold=3)
    assert len(res) == 2
    strat_ml = next(r for r in res if r["mode"] == "STRATEGY_PLUS_ML_OOF_FILTER")
    assert strat_ml["options_profitability_claimed"] is False
