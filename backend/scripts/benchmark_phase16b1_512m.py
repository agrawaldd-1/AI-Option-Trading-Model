"""
Phase 16B.1 — 30-Minute Controlled Integrated Workload Benchmark under 512 MiB limit.
Exercises:
  - Frozen ML model loading & 99-feature inference (full_99_baseline_control_binary_lr_906a5473)
  - Market event / quote processing & paper deadline monitoring
  - Concurrent API polling (/api/v1/notifications/paper/outbox & /telegram/status)
  - Automatic PaperOutboxDispatcherWorker with mocked Telegram failures (HTTP 500 & HTTP 429)
Runs strictly against nifty_options_test and never touches nifty_options_ai or live Telegram.
"""
from __future__ import annotations

import json
import os
import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
import httpx
import joblib
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import sessionmaker

# Ensure /app is on sys.path
if "/app" not in sys.path:
    sys.path.insert(0, "/app")

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.paper_trading import PaperNotificationOutbox
from app.services.notifications import (
    PaperOutboxDispatcherWorker,
    TelegramNotifier,
    enqueue_paper_notification,
    get_outbox_overflow_dropped_count,
)
from app.services.paper_trading import (
    authorize_paper_session,
    get_or_create_paper_account,
    run_paper_deadline_tick,
)
from app.services.scheduler import verify_frozen_artifact_checksums

from app.core.config import Settings, get_settings

DURATION_SECONDS = int(os.environ.get("BENCH_DURATION_SECONDS", "1800"))
_base_db_url = get_settings().DATABASE_URL
TEST_DB_URL = os.environ.get("BENCH_DATABASE_URL", _base_db_url.rsplit("/", 1)[0] + "/nifty_options_test")


def _rss_mb() -> float:
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return round(kb / 1024.0, 2)
    except Exception:
        pass
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)


def _cgroup_mem_mb() -> float | None:
    for p in ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return round(int(f.read().strip()) / (1024.0 * 1024.0), 2)
        except Exception:
            continue
    return None


def main() -> None:
    checksums = verify_frozen_artifact_checksums()
    assert checksums["all_matched"], f"Frozen checksum mismatch: {checksums}"

    pipeline = joblib.load("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/binary_movement_pipeline.joblib")
    calibrator = joblib.load("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/binary_movement_calibrator_sigmoid.joblib")
    with open("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/feature_schema.json", "r", encoding="utf-8") as f:
        schema = json.load(f)
    feature_names = list(getattr(pipeline, "feature_names_in_", [])) or schema.get("features") or schema.get("feature_names") or [f"f_{i}" for i in range(99)]
    n_features = len(feature_names)

    engine = create_engine(TEST_DB_URL, pool_pre_ping=True, pool_size=5, max_overflow=5)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    query_count = 0

    @event.listens_for(engine, "before_cursor_execute")
    def _count_queries(*_args, **_kwargs) -> None:
        nonlocal query_count
        query_count += 1

    bench_settings = Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        RISK_OPERATOR_ID="bench_operator",
        PAPER_TRADING_ENABLED=True,
        PAPER_SESSION_AUTHORIZED=True,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
        TELEGRAM_ALERTS_ENABLED=True,
        TELEGRAM_BOT_TOKEN="123456789:MockBenchTokenSecretValueXYZ",
        TELEGRAM_CHAT_ID="99887766",
        TELEGRAM_ALLOWED_CHAT_IDS=["99887766"],
        TELEGRAM_WEBHOOK_SECRET="whsec_bench_123456",
        TELEGRAM_MAX_RETRIES=0,
        TELEGRAM_RATE_LIMIT_PER_MIN=60,
    )

    # Mocked Telegram transport: deterministic mix of 200, 500, and 429 Retry-After: 1
    req_counter = 0

    def _mock_tg(request: httpx.Request) -> httpx.Response:
        nonlocal req_counter
        req_counter += 1
        mod = req_counter % 10
        if mod == 3:
            return httpx.Response(500, json={"ok": False})
        if mod == 7:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"ok": False})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": req_counter}})

    mock_notifier = TelegramNotifier(
        settings=bench_settings,
        http_client=httpx.Client(transport=httpx.MockTransport(_mock_tg)),
    )

    # Seed clean benchmark account & session
    db0 = SessionLocal()
    try:
        db0.execute(text("DELETE FROM paper_notification_outbox WHERE account_uid = 'PAPER_BENCH'"))
        db0.commit()
        get_or_create_paper_account(db0, account_uid="PAPER_BENCH")
        now0 = datetime.now(timezone.utc)
        authorize_paper_session(
            db0,
            account_uid="PAPER_BENCH",
            session_date_ist=now0.date(),
            operator_id="bench_operator",
            operator_api_key="b" * 24,
            as_of_timestamp=now0,
            settings=bench_settings,
        )
    finally:
        db0.close()

    def _override_db():
        d = SessionLocal()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_db] = _override_db

    # Patch settings for API endpoints
    import app.api.v1.risk as risk_api
    import app.api.v1.notifications as notif_api

    orig_risk_gs = risk_api.get_settings
    orig_notif_gs = notif_api.get_settings
    risk_api.get_settings = lambda: bench_settings
    notif_api.get_settings = lambda: bench_settings

    wkr = PaperOutboxDispatcherWorker(poll_interval_seconds=1.0, batch_size=25, claim_ttl_seconds=15.0)
    wkr.start(session_factory=SessionLocal, settings=bench_settings, notifier=mock_notifier)

    client = TestClient(app)
    headers = {"X-Risk-Auth-Token": "b" * 24}

    start_mono = time.monotonic()
    start_cpu = time.process_time()
    rss_samples: list[float] = []
    cgroup_samples: list[float] = []
    latencies_ms: list[float] = []
    events_enqueued = 0
    ml_inferences = 0
    deadline_ticks = 0
    api_polls = 0
    next_report = start_mono + 60.0

    rng = np.random.default_rng(42)

    try:
        while (time.monotonic() - start_mono) < DURATION_SECONDS:
            cycle_t0 = time.monotonic()

            # 1. Frozen ML inference on 99-feature vector
            x_df = pd.DataFrame(rng.normal(0.0, 1.0, size=(1, n_features)), columns=feature_names)
            raw_score = float(pipeline.decision_function(x_df)[0])
            _cal_prob = float(calibrator.predict_proba(x_df)[0][1])
            ml_inferences += 1

            # 2. Enqueue a paper notification + deadline tick
            db = SessionLocal()
            try:
                now = datetime.now(timezone.utc)
                if events_enqueued % 2 == 0:
                    enqueue_paper_notification(
                        db,
                        account_uid="PAPER_BENCH",
                        event_type="PAPER_ENTRY_FILLED",
                        dedup_key=f"bench_{uuid.uuid4().hex[:12]}",
                        payload={
                            "account_uid": "PAPER_BENCH",
                            "contract_symbol": "NSE:NIFTY2710724000CE",
                            "direction": "BUY_CE",
                            "fill_qty": 75,
                            "fill_price": "150.25",
                            "ml_raw_score": f"{raw_score:.6f}",
                            "cost_basis_inr": "11268.75",
                            "entry_charges_inr": "25.00",
                            "stop_loss_price": "120.00",
                            "target_price": "200.00",
                            "available_cash_after": "488706.25",
                            "total_equity_after": "500000.00",
                        },
                        max_attempts=3,
                        as_of_timestamp=now,
                        settings=bench_settings,
                    )
                    events_enqueued += 1
                else:
                    run_paper_deadline_tick(db, account_uid="PAPER_BENCH", as_of_timestamp=now, settings=bench_settings)
                    deadline_ticks += 1
                    events_enqueued += 1
            finally:
                db.close()

            # 3. Concurrent API polling
            def _poll(ep: str) -> int:
                return client.get(ep, headers=headers).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = list(pool.map(_poll, ["/api/v1/notifications/paper/outbox", "/api/v1/notifications/telegram/status"]))
            api_polls += len(codes)

            latencies_ms.append(round((time.monotonic() - cycle_t0) * 1000.0, 2))
            rss_samples.append(_rss_mb())
            cg = _cgroup_mem_mb()
            if cg is not None:
                cgroup_samples.append(cg)

            now_m = time.monotonic()
            if now_m >= next_report:
                elapsed = int(now_m - start_mono)
                print(
                    f"[BENCH {elapsed:4d}s] rss_mb={rss_samples[-1]} cgroup_mb={cg} "
                    f"ml={ml_inferences} ticks={deadline_ticks} api_polls={api_polls} "
                    f"wkr_sent={wkr.total_sent} wkr_fail={wkr.total_failed} wkr_dead={wkr.total_dead_letter} queries={query_count}",
                    flush=True,
                )
                next_report = now_m + 60.0

            time.sleep(1.0)
    finally:
        wkr.stop()
        risk_api.get_settings = orig_risk_gs
        notif_api.get_settings = orig_notif_gs
        app.dependency_overrides.clear()

    total_elapsed = round(time.monotonic() - start_mono, 2)
    cpu_sec = round(time.process_time() - start_cpu, 2)

    db_end = SessionLocal()
    try:
        q_depth = db_end.execute(
            select(func.count(PaperNotificationOutbox.id)).where(
                PaperNotificationOutbox.account_uid == "PAPER_BENCH",
                PaperNotificationOutbox.status.in_(("PENDING", "FAILED_RETRYABLE", "CLAIMED")),
            )
        ).scalar() or 0
        dead_cnt = db_end.execute(
            select(func.count(PaperNotificationOutbox.id)).where(
                PaperNotificationOutbox.account_uid == "PAPER_BENCH",
                PaperNotificationOutbox.status == "DEAD_LETTER",
            )
        ).scalar() or 0
        sent_cnt = db_end.execute(
            select(func.count(PaperNotificationOutbox.id)).where(
                PaperNotificationOutbox.account_uid == "PAPER_BENCH",
                PaperNotificationOutbox.status == "SENT",
            )
        ).scalar() or 0
        db_end.execute(text("DELETE FROM paper_notification_outbox WHERE account_uid = 'PAPER_BENCH'"))
        db_end.commit()
    finally:
        db_end.close()

    lat_sorted = sorted(latencies_ms) if latencies_ms else [0.0]
    p50 = lat_sorted[len(lat_sorted) // 2]
    p95 = lat_sorted[min(len(lat_sorted) - 1, int(len(lat_sorted) * 0.95))]
    summary = {
        "duration_seconds": total_elapsed,
        "cpu_seconds": cpu_sec,
        "cpu_avg_pct": round((cpu_sec / max(1.0, total_elapsed)) * 100.0, 2),
        "rss_start_mb": rss_samples[0] if rss_samples else None,
        "rss_end_mb": rss_samples[-1] if rss_samples else None,
        "rss_peak_mb": max(rss_samples) if rss_samples else None,
        "rss_growth_mb": round((rss_samples[-1] - rss_samples[0]), 2) if len(rss_samples) >= 2 else 0.0,
        "cgroup_peak_mb": max(cgroup_samples) if cgroup_samples else None,
        "ml_inferences": ml_inferences,
        "deadline_ticks": deadline_ticks,
        "api_polls": api_polls,
        "db_queries_total": query_count,
        "db_queries_per_sec": round(query_count / max(1.0, total_elapsed), 2),
        "cycle_latency_p50_ms": p50,
        "cycle_latency_p95_ms": p95,
        "outbox_sent": sent_cnt,
        "outbox_dead_letter": dead_cnt,
        "outbox_remaining_queue_depth": q_depth,
        "overflow_dropped": get_outbox_overflow_dropped_count(),
        "dispatcher_metrics": wkr.metrics_snapshot(),
    }
    print("BENCHMARK_SUMMARY:", json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
