from __future__ import annotations

import hmac
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import threading
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import LiveFeedHealth
from app.models.ml import MLResearchDecisionLog
from app.models.paper_trading import (
    PaperAccount,
    PaperDailySummary,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PaperPositionEvent,
    PaperReconciliationReport,
    PaperSession,
    PaperTrade,
    PaperWorkerLease,
)
from app.models.risk import RiskTradeEvaluation
from app.services.paper_trading.portfolio import (
    _d,
    _lock_paper_account,
    _update_equity_and_drawdown,
    assert_account_invariants,
    check_paper_authorization,
    check_risk_account_consistency,
    reconstruct_portfolio_state,
    sync_risk_capital_account,
)
from app.services.scheduler import verify_frozen_artifact_checksums

IST = ZoneInfo("Asia/Kolkata")

PAPER_SESSION_STATES: tuple[str, ...] = (
    "NOT_AUTHORIZED",
    "AUTHORIZED",
    "PRE_MARKET_READY",
    "OBSERVATION",
    "ACTIVE",
    "ENTRY_CLOSED",
    "SQUARE_OFF",
    "RECONCILING",
    "COMPLETED",
    "DEGRADED",
    "FAILED",
    "UNRESOLVED_EXPOSURE",
)

ALLOWED_SESSION_TRANSITIONS: dict[str, set[str]] = {
    "NOT_AUTHORIZED": {"AUTHORIZED", "FAILED"},
    "AUTHORIZED": {"PRE_MARKET_READY", "OBSERVATION", "ACTIVE", "DEGRADED", "FAILED", "ENTRY_CLOSED"},
    "PRE_MARKET_READY": {"OBSERVATION", "ACTIVE", "DEGRADED", "FAILED", "ENTRY_CLOSED"},
    "OBSERVATION": {"ACTIVE", "ENTRY_CLOSED", "SQUARE_OFF", "DEGRADED", "FAILED"},
    "ACTIVE": {"ENTRY_CLOSED", "SQUARE_OFF", "DEGRADED", "FAILED"},
    "ENTRY_CLOSED": {"SQUARE_OFF", "RECONCILING", "COMPLETED", "UNRESOLVED_EXPOSURE", "DEGRADED", "FAILED"},
    "SQUARE_OFF": {"RECONCILING", "COMPLETED", "UNRESOLVED_EXPOSURE", "DEGRADED", "FAILED"},
    "RECONCILING": {"COMPLETED", "UNRESOLVED_EXPOSURE", "FAILED"},
    "DEGRADED": {"ACTIVE", "ENTRY_CLOSED", "SQUARE_OFF", "RECONCILING", "FAILED", "UNRESOLVED_EXPOSURE"},
    "UNRESOLVED_EXPOSURE": {"RECONCILING", "COMPLETED", "FAILED"},
    "COMPLETED": set(),
    "FAILED": set(),
}


def _authenticate_operator(operator_id: str, operator_api_key: str, s: Settings) -> bool:
    return bool(
        operator_id
        and operator_id.strip()
        and operator_api_key
        and len(s.RISK_OPERATOR_API_KEY) >= 8
        and hmac.compare_digest(operator_api_key, s.RISK_OPERATOR_API_KEY)
    )


def authorize_paper_session(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date | None = None,
    operator_id: str,
    operator_api_key: str,
    expires_at_utc: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    settings: Settings | None = None,
) -> PaperSession:
    """Create or renew a date-bounded, expiry-bounded paper session authorization."""
    s = settings or get_settings()
    ok, err = check_paper_authorization(s)
    if not ok:
        raise PermissionError(err or "PAPER_TRADING_DISABLED")
    if not _authenticate_operator(operator_id, operator_api_key, s):
        raise PermissionError("OPERATOR_AUTHENTICATION_FAILED")

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess_date = session_date_ist or now.astimezone(IST).date()

    # Bound expiry strictly within the same IST trading day (<= 15:35 IST)
    session_end_ist = datetime.combine(sess_date, time(15, 35), tzinfo=IST).astimezone(timezone.utc)
    exp = expires_at_utc or session_end_ist
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    bounded_exp = min(exp, session_end_ist)

    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
    ).scalar_one_or_none()
    if sess is None:
        sess = PaperSession(
            session_uid=f"psess_{uuid.uuid4().hex[:16]}",
            account_uid=account_uid,
            session_date_ist=sess_date,
            status="AUTHORIZED",
            authorized_by=operator_id.strip(),
            authorized_at=now,
            expires_at=bounded_exp,
            revoked=False,
            paper_only=True,
            execution_authorized=False,
            created_at=now,
            updated_at=now,
        )
        db.add(sess)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            sess = db.execute(
                select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
            ).scalar_one()
    else:
        sess.status = "AUTHORIZED"
        sess.authorized_by = operator_id.strip()
        sess.authorized_at = now
        sess.expires_at = bounded_exp
        sess.revoked = False
        sess.revoked_at = None
        sess.revoked_by = None
        sess.revoked_reason = None
        sess.updated_at = now

    from app.services.notifications.paper_notifications import enqueue_paper_notification

    enqueue_paper_notification(
        db,
        account_uid=account_uid,
        event_type="PAPER_SESSION_AUTHORIZED",
        dedup_key=f"paper_sess_auth:{sess.session_uid if sess.session_uid else sess_date.isoformat()}:{now.isoformat()}",
        payload={"account_uid": account_uid, "session_date_ist": sess_date.isoformat(), "authorized_by": sess.authorized_by, "expires_at": sess.expires_at.isoformat() if sess.expires_at else None},
        as_of_timestamp=now,
        settings=s,
        commit=False,
    )
    db.commit()
    db.refresh(sess)
    return sess


def revoke_paper_session(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date,
    operator_id: str,
    operator_api_key: str,
    reason: str,
    as_of_timestamp: datetime | None = None,
    settings: Settings | None = None,
) -> PaperSession:
    """Immediately revoke paper session authorization (blocks new entries, allows safe exits)."""
    s = settings or get_settings()
    if not _authenticate_operator(operator_id, operator_api_key, s):
        raise PermissionError("OPERATOR_AUTHENTICATION_FAILED")
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == session_date_ist)
    ).scalar_one_or_none()
    if sess is None:
        raise ValueError(f"PaperSession not found for {account_uid} on {session_date_ist}")
    sess.revoked = True
    sess.revoked_at = now
    sess.revoked_by = operator_id.strip()
    sess.revoked_reason = reason
    if sess.status in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION", "ACTIVE"):
        sess.status = "ENTRY_CLOSED"
    sess.updated_at = now
    from app.services.notifications.paper_notifications import enqueue_paper_notification

    enqueue_paper_notification(
        db,
        account_uid=account_uid,
        event_type="PAPER_SESSION_REVOKED",
        dedup_key=f"paper_sess_rev:{sess.session_uid}:{sess.revoked_at.isoformat() if sess.revoked_at else session_date_ist.isoformat()}",
        payload={"account_uid": account_uid, "session_date_ist": session_date_ist.isoformat(), "reason": reason},
        as_of_timestamp=now,
        settings=s,
        commit=False,
    )
    db.commit()
    db.refresh(sess)
    return sess


def transition_paper_session(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date,
    new_status: str,
    as_of_timestamp: datetime | None = None,
) -> PaperSession:
    """Transition a PaperSession along ALLOWED_SESSION_TRANSITIONS."""
    if new_status not in PAPER_SESSION_STATES:
        raise ValueError(f"Unknown session state: {new_status}")
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == session_date_ist)
    ).scalar_one_or_none()
    if sess is None:
        raise ValueError(f"PaperSession not found for {account_uid} on {session_date_ist}")
    if sess.status != new_status:
        allowed = ALLOWED_SESSION_TRANSITIONS.get(sess.status, set())
        if new_status not in allowed:
            raise ValueError(f"Invalid PaperSession transition: {sess.status} -> {new_status}")
        sess.status = new_status
        sess.updated_at = now
        db.commit()
        db.refresh(sess)
    return sess


def recover_paper_account_state(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    as_of_timestamp: datetime | None = None,
    stale_reservation_ttl_seconds: float = 120.0,
) -> dict[str, Any]:
    """
    Crash & restart recovery:
      1. Release stale RESERVED orders that have no committed PaperFill AND have exceeded
         stale_reservation_ttl_seconds (preserving active in-flight reservations).
      2. Preserve all committed fills, open positions, and pending exits.
      3. Never silently overwrite unexplained ledger mismatches.
    """
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    try:
        acc = _lock_paper_account(db, account_uid)
        stale_reserved = list(
            db.execute(
                select(PaperOrder).where(PaperOrder.account_id == acc.id, PaperOrder.status == "RESERVED")
            ).scalars().all()
        )
        released_orders: list[str] = []
        preserved_active: list[str] = []
        for ord_row in stale_reserved:
            has_fill = db.execute(select(PaperFill.id).where(PaperFill.order_id == ord_row.id).limit(1)).scalar_one_or_none()
            if has_fill is not None:
                continue
            created = ord_row.created_at if ord_row.created_at.tzinfo else ord_row.created_at.replace(tzinfo=timezone.utc)
            age_sec = (now - created).total_seconds()
            if stale_reservation_ttl_seconds > 0 and age_sec < stale_reservation_ttl_seconds:
                preserved_active.append(ord_row.order_uid)
                continue
            amt = _d(ord_row.reserved_amount_inr)
            if _d(acc.reserved_capital) >= amt:
                acc.reserved_capital = _d(acc.reserved_capital) - amt
                acc.available_cash = _d(acc.available_cash) + amt
            ord_row.status = "CANCELLED"
            ord_row.rejection_reason = "CRASH_RECOVERY_STALE_RESERVATION_RELEASED"
            ord_row.updated_at = now
            released_orders.append(ord_row.order_uid)

        if released_orders:
            acc.updated_at = now
            _update_equity_and_drawdown(acc)
            sync_risk_capital_account(db, acc, as_of_utc=now)
            from app.services.notifications.paper_notifications import enqueue_paper_notification

            enqueue_paper_notification(
                db,
                account_uid=account_uid,
                event_type="PAPER_WORKER_RECOVERY",
                dedup_key=f"paper_recovery:{account_uid}:{':'.join(sorted(released_orders))[:80]}",
                payload={"account_uid": account_uid, "released_orders": released_orders, "count": len(released_orders)},
                as_of_timestamp=now,
                commit=False,
            )

        open_positions = list(
            db.execute(
                select(PaperPosition).where(
                    PaperPosition.account_id == acc.id,
                    PaperPosition.status.in_(("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT")),
                )
            ).scalars().all()
        )
        active_cnt = len(open_positions)
        pending_cnt = sum(1 for p in open_positions if p.status == "PENDING_EXIT")
        unresolved_cnt = sum(1 for p in open_positions if p.status == "UNRESOLVED_EXIT")
        db.commit()
        return {
            "recovered": True,
            "account_uid": account_uid,
            "released_stale_reservations": released_orders,
            "preserved_active_reservations": preserved_active,
            "active_positions_count": active_cnt,
            "pending_exits_count": pending_cnt,
            "unresolved_exits_count": unresolved_cnt,
        }
    except Exception:
        db.rollback()
        raise


def run_paper_deadline_tick(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    owner_uid: str | None = None,
    as_of_timestamp: datetime | None = None,
    feed_connected: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Independent, bounded, restart-safe time-based deadline controller.
    Operates even when no new market quote or 5m candle arrives:
      - >= 14:45 IST: blocks new entries (ENTRY_CLOSED)
      - >= 15:15 IST: triggers mandatory square-off attempt (SQUARE_OFF)
      - >= 15:30 IST: finalizes unresolved exposure (UNRESOLVED_EXPOSURE) and daily summary
      - Also runs monitor_open_positions for holding-time, stale-quote, kill-switch, and disconnect checks.
    """
    from app.services.paper_trading.position_monitor import (
        monitor_open_positions,
        run_mandatory_square_off,
    )
    from app.services.risk.configuration import load_risk_config

    s = settings or get_settings()
    ok, err = check_paper_authorization(s)
    if not ok:
        return {"ran": False, "reason": err}

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if owner_uid is not None and not verify_paper_worker_lease_owner(
        db, account_uid=account_uid, owner_uid=owner_uid, as_of_timestamp=now
    ):
        return {"ran": False, "reason": "STALE_LEASE_OWNER_FENCED"}
    ist_now = now.astimezone(IST)
    sess_date = ist_now.date()
    cfg, _ = load_risk_config()

    t_entry_start = datetime.strptime(s.PAPER_ENTRY_START_IST, "%H:%M").time()
    t_cutoff = datetime.strptime(cfg.session_and_expiry.entry_cutoff_ist, "%H:%M").time()
    t_sqoff = datetime.strptime(cfg.session_and_expiry.mandatory_square_off_ist, "%H:%M").time()
    t_close = time(15, 30)

    from app.services.notifications.paper_notifications import enqueue_paper_notification

    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
    ).scalar_one_or_none()
    if sess is not None and sess.expires_at is not None:
        exp_utc = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
        if now >= exp_utc and sess.status in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION", "ACTIVE"):
            sess.status = "ENTRY_CLOSED"
            sess.updated_at = now
            enqueue_paper_notification(
                db,
                account_uid=account_uid,
                event_type="PAPER_SESSION_EXPIRED",
                dedup_key=f"paper_sess_exp:{sess.session_uid}",
                payload={"account_uid": account_uid, "session_date_ist": sess_date.isoformat(), "expires_at": exp_utc.isoformat()},
                as_of_timestamp=now,
                settings=s,
                commit=False,
            )
            db.commit()

    if sess is not None and sess.status in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION") and ist_now.time() >= time(9, 15) and ist_now.time() < t_cutoff:
        sess.status = "ACTIVE" if ist_now.time() >= t_entry_start else "OBSERVATION"
        sess.updated_at = now
        enqueue_paper_notification(
            db,
            account_uid=account_uid,
            event_type="PAPER_SESSION_STARTED",
            dedup_key=f"paper_sess_start:{account_uid}:{sess_date.isoformat()}",
            payload={"account_uid": account_uid, "session_date_ist": sess_date.isoformat(), "status": sess.status},
            as_of_timestamp=now,
            settings=s,
            commit=False,
        )
        db.commit()

    if sess is not None and sess.status == "ACTIVE" and t_entry_start <= ist_now.time() < t_cutoff:
        enqueue_paper_notification(
            db,
            account_uid=account_uid,
            event_type="PAPER_ENTRY_WINDOW_OPENED",
            dedup_key=f"paper_entry_open:{account_uid}:{sess_date.isoformat()}",
            payload={"account_uid": account_uid, "session_date_ist": sess_date.isoformat(), "entry_start_ist": s.PAPER_ENTRY_START_IST},
            as_of_timestamp=now,
            settings=s,
            commit=True,
        )

    if ist_now.time() >= t_cutoff and sess is not None and sess.status in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION", "ACTIVE"):
        sess.status = "ENTRY_CLOSED"
        sess.updated_at = now
        enqueue_paper_notification(
            db,
            account_uid=account_uid,
            event_type="PAPER_ENTRY_CUTOFF_REACHED",
            dedup_key=f"paper_entry_cutoff:{account_uid}:{sess_date.isoformat()}",
            payload={"account_uid": account_uid, "session_date_ist": sess_date.isoformat(), "cutoff_ist": cfg.session_and_expiry.entry_cutoff_ist},
            as_of_timestamp=now,
            settings=s,
            commit=False,
        )
        db.commit()

    sqoff_res = None
    if ist_now.time() >= t_sqoff:
        if sess is not None and sess.status in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION", "ACTIVE", "ENTRY_CLOSED", "DEGRADED"):
            sess.status = "SQUARE_OFF"
            sess.updated_at = now
            enqueue_paper_notification(
                db,
                account_uid=account_uid,
                event_type="PAPER_MANDATORY_SQUARE_OFF",
                dedup_key=f"paper_sqoff:{account_uid}:{sess_date.isoformat()}",
                payload={"account_uid": account_uid, "session_date_ist": sess_date.isoformat(), "square_off_ist": cfg.session_and_expiry.mandatory_square_off_ist},
                as_of_timestamp=now,
                settings=s,
                commit=False,
            )
            db.commit()
        sqoff_res = run_mandatory_square_off(
            db,
            account_uid=account_uid,
            as_of_timestamp=now,
            feed_connected=feed_connected,
            risk_cfg=cfg,
            settings=s,
        )

    mon_res = monitor_open_positions(
        db,
        account_uid=account_uid,
        as_of_timestamp=now,
        feed_connected=feed_connected,
        risk_cfg=cfg,
        settings=s,
    )

    summary_res = None
    if ist_now.time() >= t_close:
        summary_res = generate_paper_daily_summary(
            db,
            account_uid=account_uid,
            session_date_ist=sess_date,
            as_of_timestamp=now,
        )
        if sess is not None and sess.status not in ("COMPLETED", "FAILED", "UNRESOLVED_EXPOSURE"):
            sess.status = "UNRESOLVED_EXPOSURE" if summary_res["unresolved_positions_count"] > 0 else "COMPLETED"
            sess.updated_at = now
            if sess.status == "COMPLETED":
                enqueue_paper_notification(
                    db,
                    account_uid=account_uid,
                    event_type="PAPER_SESSION_COMPLETED",
                    dedup_key=f"paper_sess_done:{account_uid}:{sess_date.isoformat()}",
                    payload={"account_uid": account_uid, "session_date_ist": sess_date.isoformat(), "completed_trades": summary_res["completed_trades"]},
                    as_of_timestamp=now,
                    settings=s,
                    commit=False,
                )
            db.commit()

    return {
        "ran": True,
        "ist_time": ist_now.isoformat(),
        "entry_closed": ist_now.time() >= t_cutoff,
        "square_off_attempted": sqoff_res is not None,
        "square_off_result": sqoff_res,
        "monitoring_result": mon_res,
        "summary_generated": summary_res is not None,
    }


def acquire_paper_worker_lease(
    db: Session,
    *,
    worker_name: str = "paper_deadline_monitor",
    account_uid: str = "PAPER_DEFAULT",
    owner_uid: str,
    ttl_seconds: float = 30.0,
    as_of_timestamp: datetime | None = None,
) -> bool:
    """Acquire or take over an expired durable DB-backed worker lease atomically."""
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    expires = now + timedelta(seconds=max(5.0, float(ttl_seconds)))
    try:
        q = select(PaperWorkerLease).where(
            PaperWorkerLease.worker_name == worker_name,
            PaperWorkerLease.account_uid == account_uid,
        )
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("SET LOCAL lock_timeout = '5000ms'"))
            q = q.with_for_update()
        row = db.execute(q).scalar_one_or_none()
        if row is None:
            row = PaperWorkerLease(
                worker_name=worker_name,
                account_uid=account_uid,
                owner_uid=owner_uid,
                status="ACTIVE",
                acquired_at=now,
                heartbeat_at=now,
                lease_expires_at=expires,
            )
            db.add(row)
            db.commit()
            return True

        exp_utc = row.lease_expires_at if row.lease_expires_at.tzinfo else row.lease_expires_at.replace(tzinfo=timezone.utc)
        if row.status == "ACTIVE" and row.owner_uid != owner_uid and now < exp_utc:
            db.rollback()
            return False

        row.owner_uid = owner_uid
        row.status = "ACTIVE"
        row.acquired_at = now
        row.heartbeat_at = now
        row.lease_expires_at = expires
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False
    except Exception:
        db.rollback()
        raise


def renew_paper_worker_lease(
    db: Session,
    *,
    worker_name: str = "paper_deadline_monitor",
    account_uid: str = "PAPER_DEFAULT",
    owner_uid: str,
    ttl_seconds: float = 30.0,
    as_of_timestamp: datetime | None = None,
) -> bool:
    """Renew an active durable DB lease owned by owner_uid."""
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        row = db.execute(
            select(PaperWorkerLease).where(
                PaperWorkerLease.worker_name == worker_name,
                PaperWorkerLease.account_uid == account_uid,
                PaperWorkerLease.owner_uid == owner_uid,
                PaperWorkerLease.status == "ACTIVE",
            )
        ).scalar_one_or_none()
        if row is None:
            db.rollback()
            return False
        row.heartbeat_at = now
        row.lease_expires_at = now + timedelta(seconds=max(5.0, float(ttl_seconds)))
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False


def verify_paper_worker_lease_owner(
    db: Session,
    *,
    worker_name: str = "paper_deadline_monitor",
    account_uid: str = "PAPER_DEFAULT",
    owner_uid: str,
    as_of_timestamp: datetime | None = None,
) -> bool:
    """Fence stale workers: verify owner_uid still holds an active, unexpired DB lease."""
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    row = db.execute(
        select(PaperWorkerLease).where(
            PaperWorkerLease.worker_name == worker_name,
            PaperWorkerLease.account_uid == account_uid,
        )
    ).scalar_one_or_none()
    if row is None or row.status != "ACTIVE" or row.owner_uid != owner_uid:
        return False
    exp_utc = row.lease_expires_at if row.lease_expires_at.tzinfo else row.lease_expires_at.replace(tzinfo=timezone.utc)
    return now < exp_utc


def release_paper_worker_lease(
    db: Session,
    *,
    worker_name: str = "paper_deadline_monitor",
    account_uid: str = "PAPER_DEFAULT",
    owner_uid: str,
) -> bool:
    """Release an active durable DB lease owned by owner_uid."""
    try:
        row = db.execute(
            select(PaperWorkerLease).where(
                PaperWorkerLease.worker_name == worker_name,
                PaperWorkerLease.account_uid == account_uid,
                PaperWorkerLease.owner_uid == owner_uid,
            )
        ).scalar_one_or_none()
        if row is None:
            db.rollback()
            return False
        row.status = "RELEASED"
        row.heartbeat_at = datetime.now(timezone.utc)
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False


class PaperDeadlineMonitorWorker:
    """Singleton bounded timer worker with durable DB lease coordination."""

    def __init__(self, poll_interval_seconds: float = 5.0, lease_ttl_seconds: float = 30.0) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._session_factory: Any = None
        self._account_uid: str = "PAPER_DEFAULT"
        self.owner_uid: str = f"worker_{uuid.uuid4().hex[:12]}"
        self.poll_interval_seconds = max(1.0, float(poll_interval_seconds))
        self.lease_ttl_seconds = max(10.0, float(lease_ttl_seconds))

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, session_factory: Any, *, account_uid: str = "PAPER_DEFAULT", settings: Settings | None = None) -> bool:
        with self._lock:
            if self.is_running():
                return False
            db_init = session_factory()
            try:
                acquired = acquire_paper_worker_lease(
                    db_init,
                    account_uid=account_uid,
                    owner_uid=self.owner_uid,
                    ttl_seconds=self.lease_ttl_seconds,
                )
            finally:
                db_init.close()
            if not acquired:
                return False

            self._session_factory = session_factory
            self._account_uid = account_uid
            self._stop_event.clear()

            def _loop() -> None:
                while not self._stop_event.is_set():
                    db = session_factory()
                    try:
                        if not renew_paper_worker_lease(
                            db,
                            account_uid=account_uid,
                            owner_uid=self.owner_uid,
                            ttl_seconds=self.lease_ttl_seconds,
                        ):
                            break
                        run_paper_deadline_tick(db, account_uid=account_uid, owner_uid=self.owner_uid, settings=settings)
                    except Exception:
                        db.rollback()
                    finally:
                        db.close()
                    self._stop_event.wait(self.poll_interval_seconds)

            self._thread = threading.Thread(target=_loop, name="paper-deadline-monitor", daemon=True)
            self._thread.start()
            return True

    def stop(self, timeout_sec: float = 5.0) -> None:
        with self._lock:
            self._stop_event.set()
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=timeout_sec)
            self._thread = None
            if self._session_factory is not None:
                db_rel = self._session_factory()
                try:
                    release_paper_worker_lease(
                        db_rel,
                        account_uid=self._account_uid,
                        owner_uid=self.owner_uid,
                    )
                finally:
                    db_rel.close()


_PAPER_MONITOR_WORKER = PaperDeadlineMonitorWorker()


def reconcile_daily_ledger(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date | None = None,
    as_of_timestamp: datetime | None = None,
) -> dict[str, Any]:
    """
    Independently reconstruct all PaperAccount balances from durable execution
    records and compare against PaperAccount + RiskCapitalAccount.
    Persists a durable PaperReconciliationReport; never overwrites mismatched values.
    """
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess_date = session_date_ist or now.astimezone(IST).date()

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        raise ValueError(f"PaperAccount not found: {account_uid}")

    mismatches: dict[str, Any] = {}
    try:
        recon = reconstruct_portfolio_state(db, account_uid=account_uid)
    except Exception as exc:
        recon = {"reconstructed_matches_ledger": False, "error": str(exc), "drift": {}}
        mismatches["invariant_error"] = str(exc)

    if not recon.get("reconstructed_matches_ledger"):
        mismatches["ledger_drift"] = recon.get("drift", {})

    risk_chk = check_risk_account_consistency(db, account_uid=account_uid)
    if not risk_chk.get("consistent"):
        mismatches["risk_account_mismatch"] = risk_chk

    status = "PASSED" if not mismatches else "FAILED"
    report = PaperReconciliationReport(
        report_uid=f"precon_{uuid.uuid4().hex[:16]}",
        account_uid=account_uid,
        session_date_ist=sess_date,
        status=status,
        mismatches_json=mismatches,
        reconstructed_json=recon,
        resolved=(status == "PASSED"),
        created_at=now,
    )
    db.add(report)

    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
    ).scalar_one_or_none()
    if sess is not None:
        sess.reconciliation_status = status
        sess.updated_at = now

    if status == "FAILED":
        from app.services.notifications.paper_notifications import enqueue_paper_notification

        enqueue_paper_notification(
            db,
            account_uid=account_uid,
            event_type="PAPER_RECONCILIATION_FAILED",
            dedup_key=f"paper_recon_fail:{report.report_uid}",
            payload={"account_uid": account_uid, "report_uid": report.report_uid, "session_date_ist": sess_date.isoformat()},
            as_of_timestamp=now,
            commit=False,
        )
    db.commit()
    db.refresh(report)
    return {
        "report_uid": report.report_uid,
        "status": status,
        "entry_blocked": status == "FAILED",
        "mismatches": mismatches,
        "reconstructed": recon,
    }


def resolve_reconciliation_report(
    db: Session,
    *,
    report_uid: str,
    operator_id: str,
    operator_api_key: str,
    as_of_timestamp: datetime | None = None,
    settings: Settings | None = None,
) -> PaperReconciliationReport:
    """Explicitly mark a failed reconciliation report resolved by an authenticated operator."""
    s = settings or get_settings()
    if not _authenticate_operator(operator_id, operator_api_key, s):
        raise PermissionError("OPERATOR_AUTHENTICATION_FAILED")
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    rep = db.execute(select(PaperReconciliationReport).where(PaperReconciliationReport.report_uid == report_uid)).scalar_one_or_none()
    if rep is None:
        raise ValueError(f"PaperReconciliationReport not found: {report_uid}")
    rep.resolved = True
    rep.resolved_by = operator_id.strip()
    rep.resolved_at = now
    db.commit()
    db.refresh(rep)
    return rep


def generate_paper_daily_summary(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date | None = None,
    as_of_timestamp: datetime | None = None,
) -> dict[str, Any]:
    """
    Idempotently generate/update PaperDailySummary for (account, session_date_ist).
    Zero-trade days are valid (win_rate=None). Unresolved positions are never counted as completed trades.
    """
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess_date = session_date_ist or now.astimezone(IST).date()
    sess_start_utc = datetime.combine(sess_date, time(0, 0), tzinfo=IST).astimezone(timezone.utc)
    sess_end_utc = datetime.combine(sess_date, time(23, 59, 59), tzinfo=IST).astimezone(timezone.utc)

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        raise ValueError(f"PaperAccount not found: {account_uid}")

    trades = list(
        db.execute(
            select(PaperTrade).where(PaperTrade.account_id == acc.id, PaperTrade.session_date_ist == sess_date)
        ).scalars().all()
    )
    fills_today = list(
        db.execute(
            select(PaperFill).where(
                PaperFill.account_id == acc.id,
                PaperFill.side == "BUY",
                PaperFill.fill_timestamp >= sess_start_utc,
                PaperFill.fill_timestamp <= sess_end_utc,
            )
        ).scalars().all()
    )
    unresolved = list(
        db.execute(
            select(PaperPosition).where(
                PaperPosition.account_id == acc.id,
                PaperPosition.status.in_(("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT")),
            )
        ).scalars().all()
    )

    ml_logs = list(
        db.execute(
            select(MLResearchDecisionLog).where(
                MLResearchDecisionLog.mode == "LIVE_SHADOW",
                MLResearchDecisionLog.as_of_timestamp >= sess_start_utc,
                MLResearchDecisionLog.as_of_timestamp <= sess_end_utc,
            )
        ).scalars().all()
    )
    risk_evals = list(
        db.execute(
            select(RiskTradeEvaluation).where(
                RiskTradeEvaluation.account_uid == acc.risk_account_uid,
                RiskTradeEvaluation.as_of_timestamp >= sess_start_utc,
                RiskTradeEvaluation.as_of_timestamp <= sess_end_utc,
            )
        ).scalars().all()
    )

    wins = sum(1 for t in trades if _d(t.net_pnl_inr) > Decimal("0.0000"))
    losses = sum(1 for t in trades if _d(t.net_pnl_inr) < Decimal("0.0000"))
    win_rate = round(wins / len(trades), 4) if trades else None

    gross_realized = sum((_d(t.gross_pnl_inr) for t in trades), Decimal("0.0000"))
    net_realized = sum((_d(t.net_pnl_inr) for t in trades), Decimal("0.0000"))
    total_charges = sum((_d(t.total_charges_inr) for t in trades), Decimal("0.0000"))

    exit_dist: dict[str, int] = {}
    for t in trades:
        exit_dist[t.exit_reason] = exit_dist.get(t.exit_reason, 0) + 1

    ml_rejected = sum(1 for m in ml_logs if m.decision == "REJECTED")
    missing_feat_rej = sum(
        1 for m in ml_logs if any("MISSING" in str(r) or "NON_FINITE" in str(r) for r in (m.rejection_reasons_json or []))
    )
    risk_rejected = sum(1 for r in risk_evals if r.risk_decision != "RISK_APPROVED")

    recon_res = reconcile_daily_ledger(db, account_uid=account_uid, session_date_ist=sess_date, as_of_timestamp=now)
    checksums = verify_frozen_artifact_checksums()

    existing = db.execute(
        select(PaperDailySummary).where(
            PaperDailySummary.account_id == acc.id,
            PaperDailySummary.session_date_ist == sess_date,
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = PaperDailySummary(
            account_id=acc.id,
            session_date_ist=sess_date,
            opening_equity_inr=_d(acc.initial_capital),
            closing_equity_inr=_d(acc.total_equity),
            realized_pnl_inr=net_realized,
            unrealized_pnl_inr=_d(acc.unrealized_pnl),
            total_charges_inr=total_charges,
            trades_count=len(trades),
            winning_trades=wins,
            losing_trades=losses,
            max_drawdown_pct=acc.current_drawdown_pct,
            created_at=now,
            updated_at=now,
        )
        db.add(existing)
    else:
        existing.closing_equity_inr = _d(acc.total_equity)
        existing.realized_pnl_inr = net_realized
        existing.unrealized_pnl_inr = _d(acc.unrealized_pnl)
        existing.total_charges_inr = total_charges
        existing.trades_count = len(trades)
        existing.winning_trades = wins
        existing.losing_trades = losses
        existing.max_drawdown_pct = acc.current_drawdown_pct
        existing.updated_at = now

    db.commit()
    db.refresh(existing)

    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
    ).scalar_one_or_none()

    summary_payload = {
        "session_date_ist": sess_date.isoformat(),
        "session_status": sess.status if sess else ("UNRESOLVED_EXPOSURE" if unresolved else "COMPLETED"),
        "opening_capital_inr": str(existing.opening_equity_inr),
        "closing_equity_inr": str(existing.closing_equity_inr),
        "available_cash_inr": str(_d(acc.available_cash)),
        "total_eligible_signals": sum(1 for m in ml_logs if m.decision in ("BUY_CE", "BUY_PE")),
        "ml_rejected_signals": ml_rejected,
        "missing_feature_rejections": missing_feat_rej,
        "risk_rejected_signals": risk_rejected,
        "executed_paper_entries": len(fills_today),
        "completed_trades": len(trades),
        "winning_trades": wins,
        "losing_trades": losses,
        "win_rate": win_rate,
        "gross_realized_pnl_inr": str(gross_realized),
        "net_realized_pnl_inr": str(net_realized),
        "unrealized_pnl_inr": str(_d(acc.unrealized_pnl)),
        "total_charges_inr": str(total_charges),
        "max_intraday_drawdown_pct": str(existing.max_drawdown_pct),
        "exit_reason_distribution": exit_dist,
        "unresolved_positions_count": len(unresolved),
        "unresolved_positions": [
            {
                "position_uid": p.position_uid,
                "contract_symbol": p.contract_symbol,
                "status": p.status,
                "open_qty": p.open_qty,
                "last_mark_price": str(p.last_mark_price) if p.last_mark_price is not None else None,
                "updated_at": p.updated_at.isoformat(),
            }
            for p in unresolved
        ],
        "reconciliation_status": recon_res["status"],
        "frozen_model_uid": "full_99_baseline_control_binary_lr_906a5473",
        "frozen_checksums_matched": checksums["all_matched"],
    }
    from app.services.notifications.paper_notifications import enqueue_paper_notification

    enqueue_paper_notification(
        db,
        account_uid=account_uid,
        event_type="PAPER_DAILY_REPORT",
        dedup_key=f"paper_daily:{account_uid}:{sess_date.isoformat()}",
        payload=summary_payload,
        as_of_timestamp=now,
        commit=False,
    )
    db.commit()
    return summary_payload
