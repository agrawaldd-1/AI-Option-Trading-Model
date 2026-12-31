from __future__ import annotations

import hmac
import json
import threading
import time as pytime
from collections import deque
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import LiveFeedHealth, LiveIngestionJob
from app.models.ml import MLResearchDecisionLog
from app.services.broker.fyers.authentication import get_auth_status
from app.services.cloud_db import check_db_capacity_guard
from app.services.live_data.ingestion import (
    _WORKER_MANAGER,
    start_live_ingestion_job,
    stop_live_ingestion_jobs,
)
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

# Known NSE holidays (2026 + fixed 2027 national holidays; update 2027 lunar holidays when NSE publishes circular)
NSE_HOLIDAYS: set[date] = {
    # 2026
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
    # 2027 NSE weekday holidays per NSE Circular NSE/CMTR/78111 (Ref 173/2026, Dec 22, 2026)
    date(2027, 1, 26),   # Republic Day
    date(2027, 3, 10),   # Id-Ul-Fitr (Ramadan Eid)
    date(2027, 3, 22),   # Holi
    date(2027, 3, 26),   # Good Friday
    date(2027, 4, 14),   # Dr. Baba Saheb Ambedkar Jayanti
    date(2027, 4, 15),   # Shri Ram Navami
    date(2027, 4, 19),   # Shri Mahavir Jayanti
    date(2027, 5, 17),   # Bakri Id
    date(2027, 6, 16),   # Muharram
    date(2027, 10, 29),  # Diwali Laxmi Pujan (special Muhurat Trading timings announced separately)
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
_EXEC_LOCK = threading.Lock()
STALE_WORKER_HEARTBEAT_SEC = 180.0


def is_nse_trading_day(d: date) -> tuple[bool, str | None]:
    if d.weekday() >= 5:
        return False, "WEEKEND"
    if d in NSE_HOLIDAYS:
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


def is_within_action_window(action: SchedulerAction, ist_now: datetime) -> tuple[bool, str | None]:
    """Enforce IST execution windows per action to block unauthorized post-close startups."""
    t = ist_now.time()
    if action in ("pre_market_readiness", "auth_check", "pre_market_report"):
        if not (time(8, 0) <= t < time(15, 30)):
            return False, "OUTSIDE_PRE_MARKET_OR_MARKET_WINDOW"
    elif action == "warmup":
        if not (time(8, 45) <= t < time(15, 30)):
            return False, "OUTSIDE_WARMUP_WINDOW"
    elif action == "start_session":
        if not (time(9, 15) <= t < time(15, 30)):
            return False, "OUTSIDE_MARKET_SESSION_WINDOW"
    elif action in ("end_session", "session_summary"):
        if t < time(15, 25):
            return False, "BEFORE_SESSION_CLOSE_WINDOW"
    # cleanup_session is permitted at any time for emergency shutdown
    return True, None


def _lookup_durable_idempotency(db: Session | None, key: str) -> dict[str, Any] | None:
    with _SCHED_LOCK:
        if key in _IDEMPOTENCY_RESULTS:
            return _IDEMPOTENCY_RESULTS[key]
    if db is None:
        return None
    try:
        rows = db.execute(
            select(LiveFeedHealth.error_message)
            .where(LiveFeedHealth.provider == "scheduler", LiveFeedHealth.feed_status == "SCHED_IDEMPOTENCY")
            .order_by(LiveFeedHealth.id.desc())
            .limit(200)
        ).scalars().all()
        for raw in rows:
            if not raw:
                continue
            try:
                rec = json.loads(raw)
                if rec.get("key") == key and isinstance(rec.get("result"), dict):
                    return rec["result"]
            except Exception:
                continue
    except Exception:
        return None
    return None


def _record_idempotency(db: Session | None, key: str, result: dict[str, Any]) -> None:
    with _SCHED_LOCK:
        if len(_SEEN_IDEMPOTENCY_KEYS) == _SEEN_IDEMPOTENCY_KEYS.maxlen:
            oldest = _SEEN_IDEMPOTENCY_KEYS.popleft()
            _IDEMPOTENCY_RESULTS.pop(oldest, None)
        _SEEN_IDEMPOTENCY_KEYS.append(key)
        _IDEMPOTENCY_RESULTS[key] = result
    if db is not None:
        try:
            db.add(
                LiveFeedHealth(
                    provider="scheduler",
                    feed_status="SCHED_IDEMPOTENCY",
                    ws_connected=False,
                    error_message=json.dumps({"key": key, "result": result}, default=str),
                    recorded_at=datetime.now(timezone.utc),
                )
            )
            db.commit()
        except Exception:
            db.rollback()


def verify_scheduler_request(
    *,
    secret_header: str | None,
    timestamp_header: str | None,
    idempotency_key: str | None,
    action: str = "",
    dry_run: bool = False,
    db: Session | None = None,
    settings: Settings | None = None,
    now_utc: datetime | None = None,
) -> tuple[bool, str | None, dict[str, Any] | None, str]:
    """
    Validate scheduler secret, replay protection, and durable idempotency key.
    Dry-run requests use an isolated key prefix and never consume real daily keys.
    """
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
        eff_key = f"dryrun:{idempotency_key.strip()}" if dry_run else idempotency_key.strip()
    else:
        mono_now = pytime.monotonic()
        with _SCHED_LOCK:
            while _CRON_RATE_TIMESTAMPS and (mono_now - _CRON_RATE_TIMESTAMPS[0]) >= 60.0:
                _CRON_RATE_TIMESTAMPS.popleft()
            if len(_CRON_RATE_TIMESTAMPS) >= 20:
                return False, "SCHEDULER_RATE_LIMIT_EXCEEDED", None, ""
            _CRON_RATE_TIMESTAMPS.append(mono_now)
        ist_date = cur.astimezone(IST).date().isoformat()
        if dry_run:
            eff_key = f"dryrun:{ist_date}:{action}"
        elif idempotency_key and len(idempotency_key.strip()) >= 8:
            eff_key = idempotency_key.strip()
        else:
            eff_key = f"cron:{ist_date}:{action}"

    if not dry_run and action not in ("cleanup_session", "start_session"):
        cached = _lookup_durable_idempotency(db, eff_key)
        if cached is not None:
            return True, "DUPLICATE_IDEMPOTENCY_KEY", cached, eff_key
    return True, None, None, eff_key


def reconcile_stale_running_jobs(
    db: Session,
    *,
    now_utc: datetime | None = None,
    stale_after_sec: float = STALE_WORKER_HEARTBEAT_SEC,
) -> int:
    """
    Reconcile orphaned DB RUNNING jobs left behind by an unexpected process crash/restart
    when no local worker thread is alive and the heartbeat is stale.
    """
    if _WORKER_MANAGER.is_running():
        return 0
    cur = now_utc or datetime.now(timezone.utc)
    rows = list(db.execute(select(LiveIngestionJob).where(LiveIngestionJob.status == "RUNNING")).scalars().all())
    reconciled = 0
    for r in rows:
        hb = r.last_heartbeat_at or r.started_at
        if hb.tzinfo is None:
            hb = hb.replace(tzinfo=timezone.utc)
        if (cur - hb).total_seconds() >= stale_after_sec:
            r.status = "FAILED"
            r.error_details = "STALE_WORKER_RECONCILED_ON_RESTART"
            r.completed_at = cur
            reconciled += 1
    if reconciled:
        db.commit()
    return reconciled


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
        if not dry_run:
            _record_idempotency(db, idempotency_key, res)
        return res

    win_ok, win_reason = is_within_action_window(action, ist_now)
    if not win_ok:
        return {
            "status": "OUTSIDE_EXECUTION_WINDOW",
            "reason": win_reason,
            "action": action,
            "ist_time": ist_now.strftime("%H:%M:%S"),
            "dry_run": dry_run,
            "execution_authorized": False,
            "live_trading_enabled": s.LIVE_TRADING_ENABLED,
        }

    should_persist_idempotency = False
    if action == "pre_market_readiness":
        mem = get_memory_telemetry()
        cap = check_db_capacity_guard(db, s)
        chk = verify_frozen_artifact_checksums()
        running = db.execute(select(func.count(LiveIngestionJob.id)).where(LiveIngestionJob.status == "RUNNING")).scalar() or 0
        ready = bool(cap["allow_writes"] and chk["all_matched"])
        res = {
            "status": "READY" if ready else "DEGRADED",
            "action": action,
            "dry_run": dry_run,
            "trading_day": trading_ok,
            "memory": mem,
            "db_capacity": cap,
            "frozen_checksums_ok": chk["all_matched"],
            "running_workers": running,
            "live_trading_enabled": s.LIVE_TRADING_ENABLED,
        }
        should_persist_idempotency = ready
    elif action == "auth_check":
        auth = get_auth_status(db, s)
        authed = bool(auth.get("authenticated"))
        if not dry_run:
            if authed:
                notifier.notify_event("FYERS_AUTH_SUCCESS", {"expires_at": auth.get("expires_at")}, dedup_key="FYERS_AUTH_SUCCESS")
            else:
                notifier.notify_event("FYERS_AUTH_REQUIRED", {"reason": "Token missing or expired"}, dedup_key="FYERS_AUTH_REQUIRED")
        res = {
            "status": "AUTHENTICATED" if authed else "AUTH_REQUIRED",
            "action": action,
            "dry_run": dry_run,
            "auth": auth,
            "live_trading_enabled": s.LIVE_TRADING_ENABLED,
        }
        should_persist_idempotency = authed
    elif action == "warmup":
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True, "live_trading_enabled": s.LIVE_TRADING_ENABLED}
        else:
            w = initialize_live_upstream_warmup(db, as_of_timestamp=cur)
            notifier.notify_event("WARMUP_COMPLETED", {"processed": w.get("processed")}, dedup_key="WARMUP_COMPLETED")
            res = {"status": "COMPLETED", "action": action, "dry_run": False, "warmup": w}
            should_persist_idempotency = True
    elif action == "pre_market_report":
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True, "live_trading_enabled": s.LIVE_TRADING_ENABLED}
        else:
            auth = get_auth_status(db, s)
            mem = get_memory_telemetry()
            notifier.notify_event(
                "PRE_MARKET_READINESS",
                {"authenticated": auth.get("authenticated"), "rss_mb": mem.get("rss_mb"), "dry_run": False},
                dedup_key="PRE_MARKET_REPORT",
            )
            res = {"status": "REPORT_QUEUED", "action": action, "dry_run": False}
            should_persist_idempotency = True
    elif action == "start_session":
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True, "live_trading_enabled": s.LIVE_TRADING_ENABLED}
        else:
            reconciled = reconcile_stale_running_jobs(db, now_utc=cur)
            paper_recovery = None
            if s.PAPER_TRADING_ENABLED:
                try:
                    from app.services.paper_trading.lifecycle_and_reconciliation import recover_paper_account_state

                    paper_recovery = recover_paper_account_state(db, as_of_timestamp=cur)
                except Exception as exc:
                    paper_recovery = {"recovered": False, "error": str(exc)}
            start_res = start_live_ingestion_job(db, settings=s)
            res = {
                "status": "STARTED" if start_res.get("started") else "START_REJECTED",
                "action": action,
                "dry_run": False,
                "reconciled_stale_jobs": reconciled,
                "paper_recovery": paper_recovery,
                "result": start_res,
                "live_trading_enabled": s.LIVE_TRADING_ENABLED,
            }
            should_persist_idempotency = False
    elif action == "end_session":
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True, "live_trading_enabled": s.LIVE_TRADING_ENABLED}
        else:
            paper_sqoff = None
            if s.PAPER_TRADING_ENABLED:
                try:
                    from app.services.paper_trading.position_monitor import run_mandatory_square_off

                    paper_sqoff = run_mandatory_square_off(db, as_of_timestamp=cur, settings=s)
                except Exception as exc:
                    paper_sqoff = {"completed": False, "error": str(exc)}
            stop_res = stop_live_ingestion_jobs(db)
            notifier.notify_event("CLEAN_SHUTDOWN", {"stopped_jobs": stop_res.get("stopped_jobs_count")}, dedup_key="CLEAN_SHUTDOWN")
            res = {"status": "STOPPED", "action": action, "dry_run": False, "stop": stop_res, "paper_square_off": paper_sqoff}
            should_persist_idempotency = bool(stop_res.get("stopped"))
    elif action == "cleanup_session":
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True, "live_trading_enabled": s.LIVE_TRADING_ENABLED}
        else:
            stop_res = stop_live_ingestion_jobs(db)
            notifier.notify_event("CLEAN_SHUTDOWN", {"stopped_jobs": stop_res.get("stopped_jobs_count")}, dedup_key="CLEAN_SHUTDOWN")
            res = {"status": "STOPPED", "action": action, "dry_run": False, "stop": stop_res}
            should_persist_idempotency = False
    elif action == "session_summary":
        shadow_cnt = db.execute(select(func.count(MLResearchDecisionLog.id)).where(MLResearchDecisionLog.mode == "LIVE_SHADOW")).scalar() or 0
        if dry_run:
            res = {"status": "DRY_RUN_OK", "action": action, "dry_run": True, "live_shadow_total": shadow_cnt}
        else:
            paper_summary = None
            if s.PAPER_TRADING_ENABLED:
                try:
                    from app.services.paper_trading.lifecycle_and_reconciliation import generate_paper_daily_summary

                    paper_summary = generate_paper_daily_summary(db, as_of_timestamp=cur)
                except Exception as exc:
                    paper_summary = {"error": str(exc)}
            notifier.notify_event("END_OF_SESSION_SUMMARY", {"live_shadow_total": shadow_cnt, "dry_run": False}, dedup_key="END_OF_SESSION_SUMMARY")
            res = {"status": "SUMMARY_QUEUED", "action": action, "dry_run": False, "live_shadow_total": shadow_cnt, "paper_summary": paper_summary}
            should_persist_idempotency = True
    else:
        res = {"status": "UNSUPPORTED_ACTION", "action": action}

    if not dry_run and should_persist_idempotency:
        _record_idempotency(db, idempotency_key, res)
    return res
