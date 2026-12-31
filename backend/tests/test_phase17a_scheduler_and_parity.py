from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.session import get_db
from app.main import app
from app.models.live_data import LiveFeedHealth
from app.services.ml.registry import _ARTIFACT_CACHE, load_portable_artifact
from app.services.scheduler import (
    EXPECTED_FROZEN_CHECKSUMS,
    IST,
    _IDEMPOTENCY_RESULTS,
    _SEEN_IDEMPOTENCY_KEYS,
    is_nse_trading_day,
    is_within_action_window,
    run_scheduled_action,
    verify_frozen_artifact_checksums,
    verify_scheduler_request,
)
from tests.test_phase14_fyers_live import TestSessionLocal


def _sched_settings() -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        SCHEDULER_SECRET="sched-secret-key-at-least-24-chars",
        SCHEDULER_REPLAY_WINDOW_SEC=300,
    )


def test_nse_trading_calendar_2026_and_2027_and_windows():
    assert is_nse_trading_day(date(2026, 12, 31)) == (True, None)  # Thursday
    assert is_nse_trading_day(date(2026, 12, 26)) == (False, "WEEKEND")
    assert is_nse_trading_day(date(2026, 12, 25)) == (False, "NSE_HOLIDAY")
    # Transition to 2027 (NSE Circular NSE/CMTR/78111)
    assert is_nse_trading_day(date(2027, 1, 1)) == (True, None)  # Friday
    assert is_nse_trading_day(date(2027, 1, 2)) == (False, "WEEKEND")
    assert is_nse_trading_day(date(2027, 1, 26)) == (False, "NSE_HOLIDAY")
    assert is_nse_trading_day(date(2027, 3, 10)) == (False, "NSE_HOLIDAY")
    assert is_nse_trading_day(date(2027, 10, 29)) == (False, "NSE_HOLIDAY")

    # Execution window enforcement
    assert is_within_action_window("start_session", datetime(2026, 12, 31, 9, 10, tzinfo=IST))[0] is False
    assert is_within_action_window("start_session", datetime(2026, 12, 31, 9, 15, tzinfo=IST))[0] is True
    assert is_within_action_window("start_session", datetime(2026, 12, 31, 15, 30, tzinfo=IST))[0] is False
    assert is_within_action_window("end_session", datetime(2026, 12, 31, 15, 20, tzinfo=IST))[0] is False
    assert is_within_action_window("end_session", datetime(2026, 12, 31, 15, 30, tzinfo=IST))[0] is True
    assert is_within_action_window("cleanup_session", datetime(2026, 12, 31, 2, 0, tzinfo=IST))[0] is True


def test_scheduler_auth_replay_dry_run_isolation_and_restart_idempotency(monkeypatch):
    s = _sched_settings()
    monkeypatch.setattr("app.api.v1.scheduler.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.db.session.SessionLocal", TestSessionLocal)

    def _override_get_db():
        db_gen = TestSessionLocal()
        try:
            yield db_gen
        finally:
            db_gen.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)

    _IDEMPOTENCY_RESULTS.clear()
    _SEEN_IDEMPOTENCY_KEYS.clear()
    db = TestSessionLocal()
    try:
        db.query(LiveFeedHealth).filter(LiveFeedHealth.provider == "scheduler").delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    now_iso = datetime.now(timezone.utc).isoformat()
    old_iso = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat()

    assert client.post(
        "/api/v1/scheduler/trigger",
        headers={"X-Scheduler-Secret": "wrong", "X-Scheduler-Timestamp": now_iso, "X-Idempotency-Key": "idem-key-0001"},
        json={"action": "pre_market_readiness", "dry_run": True},
    ).status_code == 401

    assert client.post(
        "/api/v1/scheduler/trigger",
        headers={"X-Scheduler-Secret": s.SCHEDULER_SECRET, "X-Scheduler-Timestamp": old_iso, "X-Idempotency-Key": "idem-key-0002"},
        json={"action": "pre_market_readiness", "dry_run": True},
    ).status_code == 401

    # Dry-run must NOT consume real execution key or send notifications
    db = TestSessionLocal()
    try:
        t_market = datetime(2026, 12, 31, 9, 15, tzinfo=IST).astimezone(timezone.utc)
        ok, err, _, k_dry = verify_scheduler_request(
            secret_header=s.SCHEDULER_SECRET, timestamp_header=None, idempotency_key=None,
            action="pre_market_report", dry_run=True, db=db, settings=s, now_utc=t_market,
        )
        assert ok and err is None
        r_dry = run_scheduled_action(db, action="pre_market_report", idempotency_key=k_dry, dry_run=True, settings=s, now_utc=t_market)
        assert r_dry["status"] == "DRY_RUN_OK"

        # Real execution immediately after dry-run must NOT be blocked
        ok2, err2, _, k_real = verify_scheduler_request(
            secret_header=s.SCHEDULER_SECRET, timestamp_header=None, idempotency_key=None,
            action="pre_market_report", dry_run=False, db=db, settings=s, now_utc=t_market,
        )
        assert ok2 and err2 is None
        r_real = run_scheduled_action(db, action="pre_market_report", idempotency_key=k_real, dry_run=False, settings=s, now_utc=t_market)
        assert r_real["status"] == "REPORT_QUEUED"

        # Simulate process restart (clear in-memory cache) -> durable DB idempotency still replays
        _IDEMPOTENCY_RESULTS.clear()
        _SEEN_IDEMPOTENCY_KEYS.clear()
        ok3, err3, cached3, _ = verify_scheduler_request(
            secret_header=s.SCHEDULER_SECRET, timestamp_header=None, idempotency_key=None,
            action="pre_market_report", dry_run=False, db=db, settings=s, now_utc=t_market,
        )
        assert ok3 and err3 == "DUPLICATE_IDEMPOTENCY_KEY" and cached3 is not None

        # Failed start_session (FYERS_DATA_ENABLED=false) must NOT permanently block retry
        _, _, _, k_start = verify_scheduler_request(
            secret_header=s.SCHEDULER_SECRET, timestamp_header=None, idempotency_key=None,
            action="start_session", dry_run=False, db=db, settings=s, now_utc=t_market,
        )
        r_fail = run_scheduled_action(db, action="start_session", idempotency_key=k_start, dry_run=False, settings=s, now_utc=t_market)
        assert r_fail["status"] == "START_REJECTED"
        ok_retry, err_retry, _, _ = verify_scheduler_request(
            secret_header=s.SCHEDULER_SECRET, timestamp_header=None, idempotency_key=None,
            action="start_session", dry_run=False, db=db, settings=s, now_utc=t_market,
        )
        assert ok_retry and err_retry is None
    finally:
        db.close()

    # Concurrent requests to cleanup_session dry_run must both succeed cleanly
    def _call_cleanup():
        return client.post(
            "/api/v1/scheduler/trigger",
            headers={"X-Scheduler-Secret": s.SCHEDULER_SECRET},
            json={"action": "cleanup_session", "dry_run": True},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: _call_cleanup(), range(2)))
    assert codes == [200, 200]
    app.dependency_overrides.clear()


def test_start_session_restart_recovery_stale_reconciliation_and_emergency_cleanup(monkeypatch):
    from app.models.live_data import LiveIngestionJob

    s = Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        SCHEDULER_SECRET="sched-secret-key-at-least-24-chars",
        FYERS_DATA_ENABLED=True,
    )
    monkeypatch.setattr("app.api.v1.scheduler.get_settings", lambda: s)
    monkeypatch.setattr("app.services.scheduler.get_auth_status", lambda db, st: {"authenticated": True})
    monkeypatch.setattr(
        "app.services.scheduler.start_live_ingestion_job",
        lambda db, settings=None: {"started": True, "job_uid": "live_recovered_1", "status": "RUNNING"},
    )
    db = TestSessionLocal()
    try:
        db.query(LiveIngestionJob).delete(synchronize_session=False)
        db.query(LiveFeedHealth).filter(LiveFeedHealth.provider == "scheduler").delete(synchronize_session=False)
        db.commit()

        t_market = datetime(2026, 12, 31, 9, 20, tzinfo=IST).astimezone(timezone.utc)
        # 1) Seed stale RUNNING job left by an unexpected process crash (>180s stale heartbeat)
        stale_job = LiveIngestionJob(
            job_uid="live_stale_crash",
            job_type="LIVE_MARKET_STREAM",
            status="RUNNING",
            symbols_count=2,
            started_at=t_market - timedelta(minutes=10),
            last_heartbeat_at=t_market - timedelta(minutes=5),
        )
        db.add(stale_job)
        db.commit()

        res = run_scheduled_action(db, action="start_session", idempotency_key="cron:2026-12-31:start_session", dry_run=False, settings=s, now_utc=t_market)
        assert res["status"] == "STARTED"
        assert res["reconciled_stale_jobs"] == 1
        db.refresh(stale_job)
        assert stale_job.status == "FAILED"
        assert stale_job.error_details == "STALE_WORKER_RECONCILED_ON_RESTART"

        # 2) Emergency cleanup_session must ALWAYS execute even after a prior cleanup
        c1 = run_scheduled_action(db, action="cleanup_session", idempotency_key="cron:2026-12-31:cleanup_session", dry_run=False, settings=s, now_utc=t_market)
        c2 = run_scheduled_action(db, action="cleanup_session", idempotency_key="cron:2026-12-31:cleanup_session", dry_run=False, settings=s, now_utc=t_market)
        assert c1["status"] == "STOPPED"
        assert c2["status"] == "STOPPED"
        assert "idempotent_replay" not in c2
    finally:
        db.close()


def test_concurrent_scheduler_execution_atomicity(monkeypatch):
    s = _sched_settings()
    monkeypatch.setattr("app.api.v1.scheduler.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.db.session.SessionLocal", TestSessionLocal)
    monkeypatch.setattr("app.services.scheduler.is_within_action_window", lambda action, ist_now: (True, None))
    _IDEMPOTENCY_RESULTS.clear()
    _SEEN_IDEMPOTENCY_KEYS.clear()
    db = TestSessionLocal()
    try:
        db.query(LiveFeedHealth).filter(LiveFeedHealth.provider == "scheduler").delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    def _override_get_db():
        db_gen = TestSessionLocal()
        try:
            yield db_gen
        finally:
            db_gen.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)

        def _fire():
            return client.post(
                "/api/v1/scheduler/trigger",
                headers={"X-Scheduler-Secret": s.SCHEDULER_SECRET},
                json={"action": "pre_market_report", "dry_run": False},
            ).json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: _fire(), range(2)))
        replays = [r for r in results if r.get("idempotent_replay") is True]
        fresh = [r for r in results if not r.get("idempotent_replay")]
        assert len(fresh) == 1
        assert len(replays) == 1
    finally:
        app.dependency_overrides.clear()
        _IDEMPOTENCY_RESULTS.clear()
        _SEEN_IDEMPOTENCY_KEYS.clear()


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
    X[:50, 0:3] = np.nan

    p_raw_dir = raw_pipe_direct.predict_proba(X)[:, 1]
    p_raw_cld = raw_pipe_cloud.predict_proba(X)[:, 1]
    p_cal_dir = cal_direct.predict_proba(X)[:, 1]
    p_cal_cld = cal_cloud.predict_proba(X)[:, 1]

    np.testing.assert_allclose(p_raw_dir, p_raw_cld, rtol=1e-8, atol=1e-10)
    np.testing.assert_allclose(p_cal_dir, p_cal_cld, rtol=1e-8, atol=1e-10)

    thr = 0.35357199572141323
    assert np.array_equal(p_raw_dir >= thr, p_raw_cld >= thr)
