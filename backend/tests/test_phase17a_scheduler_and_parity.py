from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.services.ml.registry import _ARTIFACT_CACHE, load_portable_artifact
from app.services.scheduler import (
    EXPECTED_FROZEN_CHECKSUMS,
    is_nse_trading_day,
    verify_frozen_artifact_checksums,
)


def _sched_settings() -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        SCHEDULER_SECRET="sched-secret-key-at-least-24-chars",
        SCHEDULER_REPLAY_WINDOW_SEC=300,
    )


def test_nse_trading_calendar_and_2026_12_31():
    assert is_nse_trading_day(date(2026, 12, 31)) == (True, None)  # Thursday
    assert is_nse_trading_day(date(2026, 12, 26)) == (False, "WEEKEND")  # Saturday
    assert is_nse_trading_day(date(2026, 12, 25)) == (False, "NSE_HOLIDAY")


def test_scheduler_auth_replay_idempotency_and_dry_run(monkeypatch):
    s = _sched_settings()
    monkeypatch.setattr("app.api.v1.scheduler.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    client = TestClient(app)

    now_iso = datetime.now(timezone.utc).isoformat()
    old_iso = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat()

    # Invalid secret
    r_bad = client.post(
        "/api/v1/scheduler/trigger",
        headers={"X-Scheduler-Secret": "wrong", "X-Scheduler-Timestamp": now_iso, "X-Idempotency-Key": "idem-key-0001"},
        json={"action": "pre_market_readiness", "dry_run": True},
    )
    assert r_bad.status_code == 401

    # Replay timestamp outside window
    r_replay = client.post(
        "/api/v1/scheduler/trigger",
        headers={"X-Scheduler-Secret": s.SCHEDULER_SECRET, "X-Scheduler-Timestamp": old_iso, "X-Idempotency-Key": "idem-key-0002"},
        json={"action": "pre_market_readiness", "dry_run": True},
    )
    assert r_replay.status_code == 401

    # Valid dry run + idempotency replay
    headers = {
        "X-Scheduler-Secret": s.SCHEDULER_SECRET,
        "X-Scheduler-Timestamp": now_iso,
        "X-Idempotency-Key": "idem-key-0003-valid",
    }
    r1 = client.post("/api/v1/scheduler/trigger", headers=headers, json={"action": "start_session", "dry_run": True})
    assert r1.status_code == 200
    assert r1.json()["live_trading_enabled"] is False

    r2 = client.post("/api/v1/scheduler/trigger", headers=headers, json={"action": "start_session", "dry_run": True})
    assert r2.status_code == 200
    assert r2.json().get("idempotent_replay") is True

    # Status endpoint auth
    assert client.get("/api/v1/scheduler/status").status_code == 401
    r_st = client.get("/api/v1/scheduler/status", headers={"X-Risk-Auth-Token": s.RISK_OPERATOR_API_KEY})
    assert r_st.status_code == 200
    assert r_st.json()["live_trading_enabled"] is False

    # Static-header cron-job.org mode (no X-Scheduler-Timestamp or X-Idempotency-Key)
    r_cron1 = client.post(
        "/api/v1/scheduler/trigger",
        headers={"X-Scheduler-Secret": s.SCHEDULER_SECRET},
        json={"action": "pre_market_report", "dry_run": True},
    )
    assert r_cron1.status_code == 200
    assert r_cron1.json()["status"] == "REPORT_QUEUED"

    r_cron2 = client.post(
        "/api/v1/scheduler/trigger",
        headers={"X-Scheduler-Secret": s.SCHEDULER_SECRET},
        json={"action": "pre_market_report", "dry_run": True},
    )
    assert r_cron2.status_code == 200
    assert r_cron2.json().get("idempotent_replay") is True


def test_frozen_checksums_and_cloud_parity_1000_vectors():
    chk = verify_frozen_artifact_checksums()
    assert chk["all_matched"] is True
    for k, expected in EXPECTED_FROZEN_CHECKSUMS.items():
        assert chk["artifacts"][k]["sha256"] == expected

    base = Path("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control")
    if not base.exists():
        base = Path(__file__).resolve().parents[2] / "models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control"

    raw_pipe_direct = joblib.load(base / "binary_movement_pipeline.joblib")
    cal_direct = joblib.load(base / "binary_movement_calibrator_sigmoid.joblib")

    _ARTIFACT_CACHE.clear()
    raw_pipe_cloud = load_portable_artifact(base / "binary_movement_pipeline.joblib")
    cal_cloud = load_portable_artifact(base / "binary_movement_calibrator_sigmoid.joblib")

    rng = np.random.default_rng(42)
    X = rng.normal(0.0, 1.0, size=(1000, 99))
    # Inject representative optional missing values (like opening ret_3/6/12 NaNs)
    X[:50, 0:3] = np.nan

    p_raw_dir = raw_pipe_direct.predict_proba(X)[:, 1]
    p_raw_cld = raw_pipe_cloud.predict_proba(X)[:, 1]
    p_cal_dir = cal_direct.predict_proba(X)[:, 1]
    p_cal_cld = cal_cloud.predict_proba(X)[:, 1]

    np.testing.assert_allclose(p_raw_dir, p_raw_cld, rtol=1e-8, atol=1e-10)
    np.testing.assert_allclose(p_cal_dir, p_cal_cld, rtol=1e-8, atol=1e-10)

    thr = 0.35357199572141323
    assert np.array_equal(p_raw_dir >= thr, p_raw_cld >= thr)
