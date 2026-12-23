import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.main import app
from app.services.ml.frozen_policy import load_frozen_research_policy
from app.services.ml.inference import evaluate_frozen_research_decision
from app.services.ml.monitoring import compute_score_and_feature_drift


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _write_temp_policy_fixture(tmp_path: Path) -> tuple[Path, list[str]]:
    rng = np.random.default_rng(42)
    cols = [f"f_{i}" for i in range(99)]
    X = pd.DataFrame(rng.normal(size=(120, 99)), columns=cols)
    y = (X["f_0"] + rng.normal(scale=0.5, size=120) > 0).astype(int)

    raw_pipe = Pipeline([("scaler", StandardScaler()), ("lr", LogisticRegression(max_iter=200))])
    raw_pipe.fit(X, y)
    cal_pipe = CalibratedClassifierCV(raw_pipe, method="sigmoid", cv=3)
    cal_pipe.fit(X, y)

    raw_path = tmp_path / "binary_movement_pipeline.joblib"
    cal_path = tmp_path / "binary_movement_calibrator_sigmoid.joblib"
    schema_path = tmp_path / "feature_schema.json"
    joblib.dump(raw_pipe, raw_path)
    joblib.dump(cal_pipe, cal_path)
    schema_path.write_text(json.dumps({"feature_list": cols}), encoding="utf-8")

    policy = {
        "policy_version": "11d5.1.0",
        "status": "RESEARCH_ONLY",
        "production_approved": False,
        "execution_authorized": False,
        "live_trading_enabled": False,
        "fyers_deferred": True,
        "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
        "primary_candidate": {
            "model_uid": "full_99_baseline_control_binary_lr_906a5473",
            "n_features": 99,
            "raw_artifact_path": str(raw_path),
            "raw_artifact_checksum": _sha256(raw_path),
            "calibrated_artifact_path": str(cal_path),
            "calibrated_artifact_checksum": _sha256(cal_path),
            "feature_schema_path": str(schema_path),
            "feature_schema_checksum": _sha256(schema_path),
        },
        "operating_point": {
            "target_coverage": 0.30,
            "score_type": "RAW_MOVEMENT_SCORE",
            "threshold_value": 0.50,
            "calibrated_threshold_reused": False,
            "threshold_provenance": {
                "fitted_before_scoring_period": True,
                "holdout_inspected": False,
            },
        },
    }
    pol_path = tmp_path / "frozen_policy.json"
    pol_path.write_text(json.dumps(policy), encoding="utf-8")
    return pol_path, cols


def test_frozen_policy_manifest_safety_and_provenance():
    policy = load_frozen_research_policy()
    assert policy["status"] == "RESEARCH_ONLY"
    assert policy["execution_authorized"] is False
    assert policy["live_trading_enabled"] is False
    assert policy["holdout_status"] == "INDEPENDENT_HOLDOUT_PENDING"
    assert policy["primary_candidate"]["model_uid"] == "full_99_baseline_control_binary_lr_906a5473"
    assert policy["operating_point"]["score_type"] == "RAW_MOVEMENT_SCORE"
    assert policy["operating_point"]["calibrated_threshold_reused"] is False
    assert policy["operating_point"]["threshold_provenance"]["fitted_before_scoring_period"] is True
    assert policy["operating_point"]["threshold_provenance"]["holdout_inspected"] is False
    assert policy["independent_holdout_protocol"]["min_required_sessions"] >= 60


def test_frozen_research_decision_rejections_and_raw_score_separation(tmp_path: Path):
    pol_path, cols = _write_temp_policy_fixture(tmp_path)
    dec_ts = datetime(2026, 11, 9, 9, 0, tzinfo=timezone.utc)
    av_ts = dec_ts + timedelta(minutes=5)
    fvec = {c: 0.1 for c in cols}

    # 1. Pre-candle close rejection
    r_pre = evaluate_frozen_research_decision(
        decision_timestamp=dec_ts,
        available_at=dec_ts + timedelta(minutes=3),
        feature_vector=fvec,
        strategy_direction="BUY_CE",
        policy_path=pol_path,
    )
    assert r_pre["decision"] == "REJECTED"
    assert "PREDICTION_BEFORE_CANDLE_CLOSE" in r_pre["rejection_reasons"]

    # 2. Stale feature rejection
    r_stale = evaluate_frozen_research_decision(
        decision_timestamp=dec_ts,
        available_at=av_ts,
        inference_time=av_ts + timedelta(minutes=15),
        feature_vector=fvec,
        strategy_direction="BUY_CE",
        policy_path=pol_path,
    )
    assert r_stale["decision"] == "REJECTED"
    assert "STALE_FEATURE_VECTOR" in r_stale["rejection_reasons"]

    # 3. Non-finite feature rejection
    bad_fvec = dict(fvec)
    bad_fvec[cols[0]] = float("nan")
    r_nan = evaluate_frozen_research_decision(
        decision_timestamp=dec_ts,
        available_at=av_ts,
        feature_vector=bad_fvec,
        strategy_direction="BUY_PE",
        policy_path=pol_path,
    )
    assert r_nan["decision"] == "REJECTED"
    assert any(x.startswith("NON_FINITE_FEATURES:") for x in r_nan["rejection_reasons"])

    # 4. Valid input distinguishes raw_movement_score from calibrated_movement_probability
    r_ok = evaluate_frozen_research_decision(
        decision_timestamp=dec_ts,
        available_at=av_ts,
        feature_vector=fvec,
        strategy_direction="BUY_CE",
        policy_path=pol_path,
    )
    assert r_ok["decision"] in ("ALLOW_RESEARCH_SIGNAL", "FILTERED_OUT")
    assert r_ok["raw_movement_score"] is not None
    assert r_ok["calibrated_movement_probability"] is not None
    assert r_ok["threshold_score_type"] == "RAW_MOVEMENT_SCORE"
    assert r_ok["execution_authorized"] is False
    assert r_ok["research_only"] is True
    assert "not an options win probability" in r_ok["interpretation_notice"]


def test_score_drift_detection_and_ml_status_monitoring_endpoints():
    rng = np.random.default_rng(7)
    base = rng.uniform(0.1, 0.8, size=2000).tolist()
    same = rng.uniform(0.1, 0.8, size=2000).tolist()
    shifted = rng.uniform(0.5, 0.99, size=2000).tolist()

    ok_res = compute_score_and_feature_drift(base, same)
    assert ok_res["status"] == "OK"
    alert_res = compute_score_and_feature_drift(base, shifted)
    assert alert_res["status"] in ("WARN", "ALERT")
    assert alert_res["psi"] > 0.10

    client = TestClient(app)
    s_resp = client.get("/api/v1/ml/status")
    assert s_resp.status_code == 200
    s_data = s_resp.json()
    assert s_data["execution_authorized"] is False
    assert s_data["live_trading_enabled"] is False
    assert s_data["frozen_policy"]["model_uid"] == "full_99_baseline_control_binary_lr_906a5473"

    m_resp = client.get("/api/v1/ml/monitoring")
    assert m_resp.status_code == 200
    assert m_resp.json()["paper_trading_readiness"]["logging_operational"] is True
    assert m_resp.json()["paper_trading_readiness"]["rollback_operational"] is False


def test_frozen_horizon_pinning_and_diagnostic_endpoint(tmp_path: Path):
    pol_path, cols = _write_temp_policy_fixture(tmp_path)
    dec_ts = datetime(2026, 11, 9, 9, 0, tzinfo=timezone.utc)
    av_ts = dec_ts + timedelta(minutes=5)
    fvec = {c: 0.1 for c in cols}

    r_bad_h = evaluate_frozen_research_decision(
        decision_timestamp=dec_ts,
        available_at=av_ts,
        feature_vector=fvec,
        strategy_direction="BUY_CE",
        horizon_minutes=30,
        policy_path=pol_path,
    )
    assert r_bad_h["decision"] == "REJECTED"
    assert "UNSUPPORTED_FROZEN_HORIZON:30" in r_bad_h["rejection_reasons"]

    client = TestClient(app)
    diag = client.post(
        "/api/v1/ml/research-decision/evaluate",
        json={
            "decision_timestamp": dec_ts.isoformat(),
            "available_at": av_ts.isoformat(),
            "horizon_minutes": 15,
            "strategy_direction": "BUY_CE",
            "feature_vector": fvec,
        },
    )
    assert diag.status_code == 200
    d_body = diag.json()
    assert d_body["diagnostic_only"] is True
    assert d_body["authoritative"] is False
    assert d_body["execution_authorized"] is False


def test_latest_vs_replay_separation_and_idempotent_audit_logging(tmp_path: Path):
    from sqlalchemy import select
    from app.db.session import SessionLocal
    from app.models.instrument import Instrument
    from app.models.market_candle import MarketCandle
    from app.models.ml import MLResearchDecisionLog
    from app.services.ml.inference import run_authoritative_frozen_decision

    real_art = Path("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/binary_movement_pipeline.joblib")
    pol_path: Path | None = None
    if not real_art.exists():
        pol_path, _ = _write_temp_policy_fixture(tmp_path)

    db = SessionLocal()
    try:
        inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
        has_eligible_candle = False
        if inst is not None:
            cutoff_candle_start = datetime.now(timezone.utc) - timedelta(minutes=5)
            has_eligible_candle = (
                db.execute(
                    select(MarketCandle.timestamp)
                    .where(
                        MarketCandle.instrument_id == inst.id,
                        MarketCandle.timeframe == "5m",
                        MarketCandle.quality_status == "VALID",
                        MarketCandle.timestamp <= cutoff_candle_start,
                    )
                    .limit(1)
                ).scalar_one_or_none()
                is not None
            )

        # 1. Latest uses actual server UTC clock and fails closed (STALE_FEATURE_VECTOR/MISSING_POINT_IN_TIME_FEATURES with eligible candles, MISSING_TIMESTAMPS in empty DB)
        latest_res = run_authoritative_frozen_decision(
            db, mode="LATEST", horizon_minutes=15, persist_audit=True, policy_path=pol_path
        )
        assert latest_res["authoritative"] is True
        assert latest_res["diagnostic_only"] is False
        assert latest_res["decision"] == "REJECTED"
        if has_eligible_candle:
            assert (
                "STALE_FEATURE_VECTOR" in latest_res["rejection_reasons"]
                or "MISSING_POINT_IN_TIME_FEATURES" in latest_res["rejection_reasons"]
            )
        else:
            assert "MISSING_TIMESTAMPS" in latest_res["rejection_reasons"]
        assert latest_res["audit_logged"] is True

        # 2. Historical replay with explicit causal as_of_timestamp is idempotent
        replay_ts = datetime(2026, 11, 9, 9, 55, tzinfo=timezone.utc)
        r1 = run_authoritative_frozen_decision(
            db,
            mode="HISTORICAL_REPLAY",
            as_of_timestamp=replay_ts,
            horizon_minutes=15,
            persist_audit=True,
            policy_path=pol_path,
        )
        r2 = run_authoritative_frozen_decision(
            db,
            mode="HISTORICAL_REPLAY",
            as_of_timestamp=replay_ts,
            horizon_minutes=15,
            persist_audit=True,
            policy_path=pol_path,
        )
        assert r1["authoritative"] is True
        assert r1["audit_logged"] is True
        assert r1["audit_log_id"] == r2["audit_log_id"]
        assert r1["feature_provenance"]["source"] == "POINT_IN_TIME_DB"

        cnt = (
            db.query(MLResearchDecisionLog)
            .filter(
                MLResearchDecisionLog.mode == "HISTORICAL_REPLAY",
                MLResearchDecisionLog.as_of_timestamp == replay_ts,
            )
            .count()
        )
        assert cnt == 1
    finally:
        db.close()

    client = TestClient(app)
    m_resp = client.get("/api/v1/ml/monitoring")
    assert m_resp.status_code == 200
    pr = m_resp.json()["paper_trading_readiness"]
    assert pr["logging_operational"] is True
    assert pr["logged_research_decisions_count"] >= 1
    assert pr["rollback_operational"] is False
