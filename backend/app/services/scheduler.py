from __future__ import annotations

import hmac
import threading
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import LiveIngestionJob
from app.models.ml import MLResearchDecisionLog
from app.services.broker.fyers.authentication import get_auth_status
from app.services.cloud_db import check_db_capacity_guard
from app.services.live_data.ingestion import start_live_ingestion_job, stop_live_ingestion_jobs
from app.services.live_data.upstream_pipeline import initialize_live_upstream_warmup
from app.services.ml.registry import compute_file_sha256
from app.services.monitoring.telemetry import get_memory_telemetry
from app.services.notifications.telegram import get_telegram_notifier

IST = ZoneInfo("Asia/Kolkata")

SchedulerAction = Literal[
    "pre_market_readiness",
    "auth_check",
    "warmup",
    "pre_market_report",
    "start_session",
    "end_session",
    "session_summary",
    "cleanup_session",
]

# Known NSE fixed holidays (2026) — weekends are also rejected automatically.
NSE_HOLIDAYS_2026: set[date] = {
    date(2026, 1, 26),
    date(2026, 3, 3),
    date(2026, 3, 26),
    date(2026, 3, 31),
    date(2026, 4, 3),
    date(2026, 4, 14),
    date(2026, 5, 1),
    date(2026, 5, 28),
    date(2026, 6, 26),
    date(2026, 9, 14),
    date(2026, 10, 2),
    date(2026, 10, 20),
    date(2026, 11, 10),
    date(2026, 11, 24),
    date(2026, 12, 25),
}

EXPECTED_FROZEN_CHECKSUMS: dict[str, str] = {
    "binary_movement_calibrator_sigmoid.joblib": "906a5473700e41daa1c9054a249745fa02a9273cb18874a7286ac02f226a23d3",
    "binary_movement_pipeline.joblib": "acc2c97787e0fcb4c6ac51481745dab3fb12e630e6c83d65aeac7e39ac598bd1",
    "feature_schema.json": "e61c5a5e5b529675c072d6fdf38d76faaa808457c29372021d9b0b4a54c96a21",
}

_SEEN_IDEMPOTENCY_KEYS: deque[str] = deque(maxlen=512)
_IDEMPOTENCY_RESULTS: dict[str, dict[str, Any]] = {}
_CRON_RATE_TIMESTAMPS: deque[float] = deque(maxlen=64)
_SCHED_LOCK = threading.Lock()


def is_nse_trading_day(d: date) -> tuple[bool, str | None]:
    if d.weekday() >= 5:
        return False, "WEEKEND"
    if d in NSE_HOLIDAYS_2026:
        return False, "NSE_HOLIDAY"
    return True, None


def next_nse_trading_day(from_date: date | None = None) -> date:
    d = from_date or datetime.now(IST).date()
    for _ in range(14):
        d = d + timedelta(days=1)
        ok, _ = is_nse_trading_day(d)
        if ok:
            return d
    return d


def verify_scheduler_request(
    *,
    secret_header: str | None,
    timestamp_header: str | None,
    idempotency_key: str | None,
    action: str = "",
    settings: Settings | None = None,
    now_utc: datetime | None = None,
) -> tuple[bool, str | None, dict[str, Any] | None, str]:
    """
    Validate scheduler secret, replay protection, and idempotency key.
    Supports both:
    - Signed dynamic mode (X-Scheduler-Timestamp + X-Idempotency-Key)
    - Static-header cron mode (e.g. cron-job.org with static X-Scheduler-Secret only),
      which rate-limits triggers and derives a server-side IST-date+action idempotency key.
    """
    import time as pytime

    s = settings or get_settings()
    expected_secret = s.SCHEDULER_SECRET or s.RISK_OPERATOR_API_KEY
    if not secret_header or not hmac.compare_digest(secret_header, expected_secret):
        return False, "INVALID_SCHEDULER_SECRET", None, ""

    cur = now_utc or datetime.now(timezone.utc)
    if timestamp_header:
        try:
            if timestamp_header.isdigit():
                req_ts = datetime.fromtimestamp(int(timestamp_header), tz=timezone.utc)
            else:
                req_ts = datetime.fromisoformat(timestamp_header.replace("Z", "+00:00"))
                if req_ts.tzinfo is None:
                    req_ts = req_ts.replace(tzinfo=timezone.utc)
        except Exception:
            return False, "INVALID_TIMESTAMP", None, ""
        if abs((cur - req_ts).total_seconds()) > s.SCHEDULER_REPLAY_WINDOW_SEC:
            return False, "TIMESTAMP_OUTSIDE_REPLAY_WINDOW", None, ""
        if not idempotency_key or len(idempotency_key.strip()) < 8:
            return False, "MISSING_OR_SHORT_IDEMPOTENCY_KEY", None, ""
        eff_key = idempotency_key.strip()
    else:
        # Static-header cron mode (e.g. cron-job.org): enforce rate limit + server-side daily key
        mono_now = pytime.monotonic()
        with _SCHED_LOCK:
            while _CRON_RATE_TIMESTAMPS and (mono_now - _CRON_RATE_TIMESTAMPS[0]) >= 60.0:
                _CRON_RATE_TIMESTAMPS.popleft()
            if len(_CRON_RATE_TIMESTAMPS) >= 20:
                return False, "SCHEDULER_RATE_LIMIT_EXCEEDED", None, ""
            _CRON_RATE_TIMESTAMPS.append(mono_now)
        ist_date = cur.astimezone(IST).date().isoformat()
        eff_key = (idempotency_key.strip() if idempotency_key and len(idempotency_key.strip()) >= 8 else f"cron:{ist_date}:{action}")

    with _SCHED_LOCK:
        if eff_key in _IDEMPOTENCY_RESULTS:
            return True, "DUPLICATE_IDEMPOTENCY_KEY", _IDEMPOTENCY_RESULTS[eff_key], eff_key
    return True, None, None, eff_key


def _record_idempotency(key: str, result: dict[str, Any]) -> None:
    with _SCHED_LOCK:
        if len(_SEEN_IDEMPOTENCY_KEYS) == _SEEN_IDEMPOTENCY_KEYS.maxlen:
            oldest = _SEEN_IDEMPOTENCY_KEYS.popleft()
            _IDEMPOTENCY_RESULTS.pop(oldest, None)
        _SEEN_IDEMPOTENCY_KEYS.append(key)
        _IDEMPOTENCY_RESULTS[key] = result


def verify_frozen_artifact_checksums() -> dict[str, Any]:
    base = Path("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control")
    if not base.exists():
        base = Path(__file__).resolve().parents[3] / "models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control"
    results: dict[str, Any] = {}
    all_ok = True
    for fname, expected in EXPECTED_FROZEN_CHECKSUMS.items():
        p = base / fname
        if not p.exists():
            results[fname] = {"exists": False, "matched": False}
            all_ok = False
        else:
            actual = compute_file_sha256(p)
            matched = actual == expected
            results[fname] = {"exists": True, "matched": matched, "sha256": actual}
            if not matched:
                all_ok = False
    return {"all_matched": all_ok, "artifacts": results}


def run_scheduled_action(
    db: Session,
    *,
    action: SchedulerAction,
    idempotency_key: str,
    dry_run: bool = False,
    settings: Settings | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    s = settings or get_settings()
    cur = now_utc or datetime.now(timezone.utc)
    ist_now = cur.astimezone(IST)
    trading_ok, non_trading_reason = is_nse_trading_day(ist_now.date())
    notifier = get_telegram_notifier()

    if not trading_ok and action in ("warmup", "start_session", "end_session"):
        res = {
            "status": "SKIPPED_NON_TRADING_DAY",
            "reason": non_trading_reason,
            "action": action,
            "date_ist": ist_now.date().isoformat(),
            "dry_run": dry_run,
            "execution_authorized": False,
        }
        _record_idempotency(idempotency_key, res)
        return res

    if action == "pre_market_readiness":
        mem = get_memory_telemetry()
        cap = check_db_capacity_guard(db, s)
        chk = verify_frozen_artifact_checksums()
        running = db.execute(select(func.count(LiveIngestionJob.id)).where(LiveIngestionJob.status == "RUNNING")).scalar() or 0
        res = {
            "status": "READY" if (cap["allow_writes"] and chk["all_matched"]) else "DEGRADED",
            "action": action,
            "dry_run": dry_run,
            "trading_day": trading_ok,
            "memory": mem,
            "db_capacity": cap,
            "frozen_checksums_ok": chk["all_matched"],
            "running_workers": running,
            "live_trading_enabled": s.LIVE_TRADING_ENABLED,
        }
    elif action == "auth_check":
        auth = get_auth_status(db, s)
        if auth.get("authenticated"):
            notifier.notify_event("FYERS_AUTH_SUCCESS", {"expires_at": auth.get("expires_at")}, dedup_key="FYERS_AUTH_SUCCESS")
        else:
            notifier.notify_event("FYERS_AUTH_REQUIRED", {"reason": "Token missing or expired"}, dedup_key="FYERS_AUTH_REQUIRED")
        res = {"status": "AUTHENTICATED" if auth.get("authenticated") else "AUTH_REQUIRED", "action": action, "dry_run": dry_run, "auth": auth}
    elif action == "warmup":
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True}
        else:
            w = initialize_live_upstream_warmup(db, as_of_timestamp=cur)
            notifier.notify_event("WARMUP_COMPLETED", {"processed": w.get("processed")}, dedup_key="WARMUP_COMPLETED")
            res = {"status": "COMPLETED", "action": action, "dry_run": False, "warmup": w}
    elif action == "pre_market_report":
        auth = get_auth_status(db, s)
        mem = get_memory_telemetry()
        notifier.notify_event(
            "PRE_MARKET_READINESS",
            {"authenticated": auth.get("authenticated"), "rss_mb": mem.get("rss_mb"), "dry_run": dry_run},
            dedup_key="PRE_MARKET_REPORT",
        )
        res = {"status": "REPORT_QUEUED", "action": action, "dry_run": dry_run}
    elif action == "start_session":
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True, "live_trading_enabled": s.LIVE_TRADING_ENABLED}
        else:
            res = {"status": "DELEGATED", "action": action, "dry_run": False, "result": start_live_ingestion_job(db, settings=s)}
    elif action in ("end_session", "cleanup_session"):
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True}
        else:
            stop_res = stop_live_ingestion_jobs(db)
            notifier.notify_event("CLEAN_SHUTDOWN", {"stopped_jobs": stop_res.get("stopped_jobs_count")}, dedup_key="CLEAN_SHUTDOWN")
            res = {"status": "STOPPED", "action": action, "dry_run": False, "stop": stop_res}
    elif action == "session_summary":
        shadow_cnt = db.execute(select(func.count(MLResearchDecisionLog.id)).where(MLResearchDecisionLog.mode == "LIVE_SHADOW")).scalar() or 0
        notifier.notify_event("END_OF_SESSION_SUMMARY", {"live_shadow_total": shadow_cnt, "dry_run": dry_run}, dedup_key="END_OF_SESSION_SUMMARY")
        res = {"status": "SUMMARY_QUEUED", "action": action, "dry_run": dry_run, "live_shadow_total": shadow_cnt}
    else:
        res = {"status": "UNSUPPORTED_ACTION", "action": action}

    _record_idempotency(idempotency_key, res)
    return res
