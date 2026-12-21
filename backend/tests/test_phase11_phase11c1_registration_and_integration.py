import hashlib
import json
import pickle
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.db.session import SessionLocal
from app.models.ml import ModelVersion
from app.services.ml.inference import predict_research_probabilities
from app.services.ml.integration import evaluate_strategy_with_ml_oof
from app.services.ml.registry import import_research_artifact_bundle, load_portable_artifact
from app.services.ml.wrappers import MulticlassToBinaryMoveWrapper


class _DummyEstimator:
    def __init__(self, probs):
        self._probs = np.asarray(probs, dtype=float)

    def predict_proba(self, X):
        return np.tile(self._probs, (len(X), 1))


def _build_synthetic_bundle(tmp_path: Path, *, research_only: bool = True) -> tuple[Path, str]:
    src = tmp_path / "bundle_src"
    cand = src / "full_99_baseline_control"
    cand.mkdir(parents=True, exist_ok=True)

    bin_est = _DummyEstimator([0.62, 0.38])
    mc_est = MulticlassToBinaryMoveWrapper(_DummyEstimator([0.18, 0.62, 0.20]))

    with (cand / "binary_calibrator_sigmoid.joblib").open("wb") as f:
        pickle.dump(bin_est, f)
    with (cand / "multiclass_movement_calibrator_sigmoid.joblib").open("wb") as f:
        pickle.dump(mc_est, f)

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
                "library_versions": {"python": "3.12"},
                "live_trading_enabled": False,
                "execution_authorized": False,
            }
        )
    )

    chk_lines = []
    for p in sorted(src.rglob("*")):
        if p.is_file() and p.name != "checksums.sha256":
            chk_lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(src).as_posix()}")
    (src / "checksums.sha256").write_text("\n".join(chk_lines) + "\n")

    zip_path = tmp_path / "test_11b11_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(src).as_posix())

    sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    return zip_path, sha


def test_wrapper_portability_and_fail_closed_bundle_import(tmp_path: Path) -> None:
    zip_path, sha = _build_synthetic_bundle(tmp_path, research_only=True)
    db = SessionLocal()
    try:
        # Wrong SHA-256 must fail closed
        with pytest.raises(ValueError, match="ZIP SHA-256 mismatch"):
            import_research_artifact_bundle(
                db=db,
                zip_path=zip_path,
                expected_zip_sha256="0" * 64,
                artifacts_root_dir=tmp_path / "artifacts",
            )

        # Non-RESEARCH_ONLY provenance must fail closed
        bad_zip, bad_sha = _build_synthetic_bundle(tmp_path / "bad", research_only=False)
        with pytest.raises(ValueError, match="RESEARCH_ONLY"):
            import_research_artifact_bundle(
                db=db,
                zip_path=bad_zip,
                expected_zip_sha256=bad_sha,
                artifacts_root_dir=tmp_path / "artifacts_bad",
            )

        # Valid import registers RESEARCH_CANDIDATE models and supports inference
        models = import_research_artifact_bundle(
            db=db,
            zip_path=zip_path,
            expected_zip_sha256=sha,
            artifacts_root_dir=tmp_path / "artifacts_ok",
        )
        assert len(models) == 2
        assert all(m.approval_status == "RESEARCH_CANDIDATE" for m in models)

        # Test inference with valid canonical features
        t0 = datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc)
        res = predict_research_probabilities(
            db=db,
            horizon_minutes=15,
            decision_timestamp=t0,
            available_at=t0,
            feature_vector={"f_a": 1.0, "f_b": 2.0},
        )
        assert res["probability_move"] == 0.38
        assert res["research_only"] is True
        assert res["production_approved"] is False
        assert res["execution_authorized"] is False
        assert res["holdout_status"] == "INDEPENDENT_HOLDOUT_PENDING"

        # Missing canonical feature fails closed
        res_miss = predict_research_probabilities(
            db=db,
            horizon_minutes=15,
            decision_timestamp=t0,
            available_at=t0,
            feature_vector={"f_a": 1.0},
        )
        assert res_miss["model_status"] == "REJECTED"
        assert "MISSING_CANONICAL_FEATURES:1" in res_miss["rejection_reasons"]

        # Look-ahead availability fails closed
        res_fut = predict_research_probabilities(
            db=db,
            horizon_minutes=15,
            decision_timestamp=t0,
            available_at=t0 + timedelta(minutes=5),
            feature_vector={"f_a": 1.0, "f_b": 2.0},
        )
        assert res_fut["model_status"] == "REJECTED"
        assert "LOOKAHEAD_AVAILABILITY_VIOLATION" in res_fut["rejection_reasons"]
    finally:
        # Clean up synthetic test rows from DB
        db.rollback()
        db.query(ModelVersion).filter(ModelVersion.model_uid.like("full_99_baseline_control_%")).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_strategy_integration_oof_earlier_fold_threshold() -> None:
    t0 = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
    rows_oof = []
    rows_led = []
    for i in range(30):
        ts = t0 + timedelta(minutes=5 * i)
        fold = 1 if i < 10 else (2 if i < 20 else 3)
        p_move = 0.20 + 0.02 * (i % 10)
        lbl = "UP" if (i % 10) >= 6 else "SIDEWAYS"
        rows_oof.append(
            {
                "fold": fold,
                "candidate": "full_99_baseline_control",
                "decision_timestamp": ts,
                "movement_label": lbl,
                "forward_return": 0.002 if lbl == "UP" else 0.0001,
                "oof_p_move_binary": p_move,
            }
        )
        rows_led.append(
            {
                "decision_timestamp": ts,
                "decision": "BUY_CE" if i % 2 == 0 else "NO_TRADE",
                "strategy_name": "ORB",
            }
        )

    res = evaluate_strategy_with_ml_oof(
        oof_df=pd.DataFrame(rows_oof),
        ledger_df=pd.DataFrame(rows_led),
        score_col="oof_p_move_binary",
        quantile_threshold=0.70,
        eval_fold=3,
    )
    assert len(res) == 2
    strat_only = next(r for r in res if r["mode"] == "STRATEGY_ONLY")
    strat_ml = next(r for r in res if r["mode"] == "STRATEGY_PLUS_ML_OOF_FILTER")
    assert strat_only["options_profitability_claimed"] is False
    assert strat_ml["options_profitability_claimed"] is False
    assert strat_ml["signal_count"] <= strat_only["signal_count"]
    assert strat_ml["rejection_count"] == strat_only["signal_count"] - strat_ml["signal_count"]
    assert strat_ml["movement_precision"] >= strat_only["movement_precision"]
