from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading
import time
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.models.paper_trading import PaperNotificationOutbox
from app.services.notifications.telegram import (
    TelegramNotifier,
    get_telegram_notifier,
    redact_secrets,
)

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")

CRITICAL_PAPER_EVENTS: frozenset[str] = frozenset(
    {
        "PAPER_KILL_SWITCH_HALT",
        "PAPER_UNRESOLVED_EXPOSURE",
        "PAPER_RECONCILIATION_FAILED",
        "PAPER_DAILY_LOSS_LIMIT",
        "PAPER_WEEKLY_LOSS_LIMIT",
        "PAPER_MAX_DRAWDOWN",
        "PAPER_MANDATORY_SQUARE_OFF",
    }
)

PAPER_NOTIFICATION_EVENTS: tuple[str, ...] = (
    "PAPER_ENTRY_FILLED",
    "PAPER_EXIT_FILLED",
    "PAPER_EXIT_PENDING",
    "PAPER_UNRESOLVED_EXPOSURE",
    "PAPER_PRE_MARKET_READY",
    "PAPER_SESSION_AUTHORIZED",
    "PAPER_SESSION_STARTED",
    "PAPER_SESSION_EXPIRED",
    "PAPER_SESSION_REVOKED",
    "PAPER_ENTRY_WINDOW_OPENED",
    "PAPER_ENTRY_CUTOFF_REACHED",
    "PAPER_MANDATORY_SQUARE_OFF",
    "PAPER_SESSION_COMPLETED",
    "PAPER_DAILY_LOSS_LIMIT",
    "PAPER_WEEKLY_LOSS_LIMIT",
    "PAPER_MAX_DRAWDOWN",
    "PAPER_KILL_SWITCH_HALT",
    "PAPER_RECONCILIATION_FAILED",
    "PAPER_STALE_FEED_OR_DISCONNECT",
    "PAPER_FEED_RECOVERED",
    "PAPER_WORKER_RECOVERY",
    "PAPER_RESOURCE_WARNING",
    "PAPER_DAILY_REPORT",
)

_OVERFLOW_DROPPED_COUNT = 0
_OVERFLOW_LOCK = threading.Lock()


def get_outbox_overflow_dropped_count() -> int:
    with _OVERFLOW_LOCK:
        return _OVERFLOW_DROPPED_COUNT


def _ist_now_str(ts: datetime | None = None) -> str:
    dt = ts or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def format_paper_telegram_event(event_type: str, payload: dict[str, Any] | None = None) -> str:
    """Format a paper-only Telegram notification message with explicit simulated-execution banner."""
    p = payload or {}
    time_str = p.get("time_ist") or _ist_now_str()
    header = [
        f"NIFTY AI — {event_type.replace('_', ' ')}",
        "PAPER TRADE — SIMULATED EXECUTION ONLY | Real Execution: DISABLED",
        f"Time: {time_str}",
    ]
    if event_type == "PAPER_ENTRY_FILLED":
        header.extend(
            [
                f"Account: {p.get('account_uid', 'PAPER_DEFAULT')}",
                f"Contract: {p.get('contract_symbol')} ({p.get('direction')})",
                f"Qty: {p.get('fill_qty')} | Simulated Fill: {p.get('fill_price')}",
                f"Frozen ML Movement Score: {p.get('ml_raw_score', 'N/A')}",
                f"Cost Basis: {p.get('cost_basis_inr')} | Entry Charges: {p.get('entry_charges_inr')}",
                f"SL: {p.get('stop_loss_price')} | Target: {p.get('target_price')}",
                f"Available Cash: {p.get('available_cash_after', 'N/A')} | Equity: {p.get('total_equity_after', 'N/A')}",
            ]
        )
        return "\n".join(header)
    if event_type == "PAPER_EXIT_FILLED":
        header.extend(
            [
                f"Account: {p.get('account_uid', 'PAPER_DEFAULT')}",
                f"Contract: {p.get('contract_symbol')} | Reason: {p.get('exit_reason')}",
                f"Qty: {p.get('fill_qty')} | Simulated Exit Fill: {p.get('fill_price')}",
                f"Charges: Entry={p.get('entry_charges_inr', 'N/A')} | Exit={p.get('exit_charges_inr', 'N/A')} | Total={p.get('total_trade_charges_inr')}",
                f"Gross P&L: {p.get('gross_pnl_inr')} | Net Realized P&L: {p.get('net_pnl_inr')}",
                f"Available Cash: {p.get('available_cash_after', 'N/A')} | Equity: {p.get('total_equity_after', 'N/A')}",
            ]
        )
        return "\n".join(header)
    if event_type == "PAPER_DAILY_REPORT":
        trades_cnt = int(p.get("completed_trades") or 0)
        zero_label = " [ZERO-TRADE SESSION]" if trades_cnt == 0 else ""
        header.extend(
            [
                f"Date: {p.get('session_date_ist')} | Status: {p.get('session_status')}{zero_label}",
                f"Equity: {p.get('closing_equity_inr')} (Open: {p.get('opening_capital_inr')}) | Cash: {p.get('available_cash_inr', 'N/A')}",
                f"Trades: {trades_cnt} | Win Rate: {p.get('win_rate') if p.get('win_rate') is not None else 'Unavailable (0 trades)'}",
                f"Gross P&L: {p.get('gross_realized_pnl_inr', 'N/A')} | Net P&L: {p.get('net_realized_pnl_inr')} | Charges: {p.get('total_charges_inr')}",
                f"Unresolved Exposure: {p.get('unresolved_positions_count', 0)} | Recon: {p.get('reconciliation_status')}",
                f"Model: {p.get('frozen_model_uid', 'full_99_baseline_control_binary_lr_906a5473')}",
            ]
        )
        return "\n".join(header)

    for k, v in p.items():
        if k == "time_ist":
            continue
        header.append(f"{k}: {v}")
    return "\n".join(header)


def enqueue_paper_notification(
    db: Session,
    *,
    account_uid: str,
    event_type: str,
    dedup_key: str,
    payload: dict[str, Any] | None = None,
    max_attempts: int = 3,
    as_of_timestamp: datetime | None = None,
    settings: Settings | None = None,
    commit: bool = True,
    max_pending_backlog: int = 500,
) -> PaperNotificationOutbox | None:
    """
    Idempotently persist a secret-redacted paper trading notification into
    paper_notification_outbox. When commit=False, participates in the caller's
    atomic transaction (e.g. alongside PaperFill/PaperTrade/PaperAccount).
    """
    global _OVERFLOW_DROPPED_COUNT
    s = settings or get_settings()
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    priority = 1 if event_type in CRITICAL_PAPER_EVENTS else 10
    if max_pending_backlog > 0 and priority > 1:
        pending_cnt = db.execute(
            select(func.count(PaperNotificationOutbox.id)).where(
                PaperNotificationOutbox.status.in_(("PENDING", "FAILED_RETRYABLE", "CLAIMED"))
            )
        ).scalar() or 0
        if pending_cnt >= max_pending_backlog:
            with _OVERFLOW_LOCK:
                _OVERFLOW_DROPPED_COUNT += 1
            logger.warning(
                "Outbox backlog (%d >= %d) exceeded; dropping non-critical event %s (%s)",
                pending_cnt,
                max_pending_backlog,
                event_type,
                dedup_key,
            )
            return None

    enriched_payload = dict(payload or {})
    if "time_ist" not in enriched_payload:
        enriched_payload["time_ist"] = _ist_now_str(now)

    msg_text = redact_secrets(format_paper_telegram_event(event_type, enriched_payload), s)[:4000]
    safe_payload = {k: redact_secrets(str(v), s) if isinstance(v, str) else v for k, v in enriched_payload.items()}

    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = (
            pg_insert(PaperNotificationOutbox)
            .values(
                outbox_uid=f"pnot_{uuid.uuid4().hex[:16]}",
                dedup_key=dedup_key,
                account_uid=account_uid,
                event_type=event_type,
                priority=priority,
                message_text=msg_text,
                payload_json=safe_payload,
                status="PENDING",
                attempts=0,
                max_attempts=max(1, int(max_attempts)),
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["dedup_key"])
        )
        db.execute(stmt)
        if commit:
            db.commit()
        else:
            db.flush()
    else:
        existing = db.execute(
            select(PaperNotificationOutbox).where(PaperNotificationOutbox.dedup_key == dedup_key)
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                PaperNotificationOutbox(
                    outbox_uid=f"pnot_{uuid.uuid4().hex[:16]}",
                    dedup_key=dedup_key,
                    account_uid=account_uid,
                    event_type=event_type,
                    priority=priority,
                    message_text=msg_text,
                    payload_json=safe_payload,
                    status="PENDING",
                    attempts=0,
                    max_attempts=max(1, int(max_attempts)),
                    created_at=now,
                    updated_at=now,
                )
            )
            if commit:
                db.commit()
            else:
                db.flush()

    return db.execute(
        select(PaperNotificationOutbox).where(PaperNotificationOutbox.dedup_key == dedup_key)
    ).scalar_one_or_none()


def dispatch_pending_paper_notifications(
    db: Session,
    *,
    notifier: TelegramNotifier | None = None,
    settings: Settings | None = None,
    limit: int = 25,
    as_of_timestamp: datetime | None = None,
    worker_id: str | None = None,
    claim_ttl_seconds: float = 30.0,
) -> dict[str, Any]:
    """
    Two-phase durable outbox dispatcher:
      Phase A (short DB lock): Claim due PENDING/FAILED_RETRYABLE or expired CLAIMED rows,
                               ordered by priority ASC, id ASC, and commit immediately.
      Phase B (no DB lock):    Execute external Telegram HTTP requests.
      Phase C (short DB txn):  Persist SENT, FAILED_RETRYABLE (backoff / 429 Retry-After),
                               or DEAD_LETTER status.
    """
    s = settings or get_settings()
    if not s.TELEGRAM_ALERTS_ENABLED:
        return {"dispatched": 0, "sent": 0, "failed": 0, "dead_letter": 0, "reason": "TELEGRAM_ALERTS_DISABLED"}

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    n = notifier or get_telegram_notifier()
    claimer = worker_id or f"disp_{uuid.uuid4().hex[:12]}"
    claim_exp = now + timedelta(seconds=max(5.0, float(claim_ttl_seconds)))

    due_cond = or_(
        and_(
            PaperNotificationOutbox.status.in_(("PENDING", "FAILED_RETRYABLE")),
            or_(PaperNotificationOutbox.next_retry_at.is_(None), PaperNotificationOutbox.next_retry_at <= now),
        ),
        and_(
            PaperNotificationOutbox.status == "CLAIMED",
            PaperNotificationOutbox.claim_expires_at.is_not(None),
            PaperNotificationOutbox.claim_expires_at <= now,
        ),
    )

    q = (
        select(PaperNotificationOutbox)
        .where(due_cond)
        .order_by(PaperNotificationOutbox.priority.asc(), PaperNotificationOutbox.id.asc())
        .limit(max(1, int(limit)))
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)

    claimed_rows = list(db.execute(q).scalars().all())
    if not claimed_rows:
        db.commit()
        return {"dispatched": 0, "sent": 0, "failed": 0, "dead_letter": 0}

    claimed_snapshots: list[tuple[int, str, str]] = []
    for row in claimed_rows:
        row.status = "CLAIMED"
        row.claimed_by = claimer
        row.claim_expires_at = claim_exp
        row.updated_at = now
        claimed_snapshots.append((row.id, row.message_text, row.dedup_key))
    db.commit()  # Release all DB locks BEFORE network I/O

    results: list[tuple[int, dict[str, Any]]] = []
    for row_id, msg_text, dedup_key in claimed_snapshots:
        res = n.send_message(msg_text, dedup_key=dedup_key, force=True)
        results.append((row_id, res))

    sent_cnt = 0
    failed_cnt = 0
    dead_cnt = 0
    finish_now = as_of_timestamp or datetime.now(timezone.utc)
    if finish_now.tzinfo is None:
        finish_now = finish_now.replace(tzinfo=timezone.utc)

    for row_id, res in results:
        row = db.execute(
            select(PaperNotificationOutbox).where(PaperNotificationOutbox.id == row_id)
        ).scalar_one_or_none()
        if row is None:
            continue
        row.attempts += 1
        row.claimed_by = None
        row.claim_expires_at = None
        row.updated_at = finish_now
        if res.get("sent"):
            row.status = "SENT"
            row.sent_at = finish_now
            row.last_error = None
            sent_cnt += 1
        else:
            err = redact_secrets(str(res.get("reason") or "SEND_FAILED"), s)[:500]
            row.last_error = err
            if row.attempts >= row.max_attempts:
                row.status = "DEAD_LETTER"
                dead_cnt += 1
            else:
                backoff_sec = min(60.0, float(5 * (2 ** row.attempts)))
                retry_after = res.get("retry_after_seconds")
                if retry_after is not None:
                    backoff_sec = max(backoff_sec, float(retry_after))
                row.status = "FAILED_RETRYABLE"
                row.next_retry_at = finish_now + timedelta(seconds=backoff_sec)
            failed_cnt += 1

    db.commit()
    return {
        "dispatched": len(claimed_snapshots),
        "sent": sent_cnt,
        "failed": failed_cnt,
        "dead_letter": dead_cnt,
    }


class PaperOutboxDispatcherWorker:
    """Bounded background worker that automatically dispatches paper_notification_outbox."""

    def __init__(self, *, poll_interval_seconds: float = 2.0, batch_size: int = 25, claim_ttl_seconds: float = 30.0) -> None:
        self.poll_interval_seconds = max(0.2, float(poll_interval_seconds))
        self.batch_size = max(1, int(batch_size))
        self.claim_ttl_seconds = max(5.0, float(claim_ttl_seconds))
        self.worker_id = f"outbox_wkr_{uuid.uuid4().hex[:8]}"
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._session_factory: Any = None
        self.cycles = 0
        self.total_dispatched = 0
        self.total_sent = 0
        self.total_failed = 0
        self.total_dead_letter = 0
        self.last_cycle_latency_ms = 0.0
        self.last_error: str | None = None
        self.last_cycle_at: str | None = None

    def start(self, *, session_factory: Any, settings: Settings | None = None, notifier: TelegramNotifier | None = None) -> bool:
        s = settings or get_settings()
        if not s.TELEGRAM_ALERTS_ENABLED:
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._session_factory = session_factory
            self._stop_event.clear()

            def _loop() -> None:
                while not self._stop_event.is_set():
                    t0 = time.monotonic()
                    db = self._session_factory()
                    try:
                        res = dispatch_pending_paper_notifications(
                            db,
                            notifier=notifier,
                            settings=s,
                            limit=self.batch_size,
                            worker_id=self.worker_id,
                            claim_ttl_seconds=self.claim_ttl_seconds,
                        )
                        self.cycles += 1
                        self.total_dispatched += int(res.get("dispatched", 0))
                        self.total_sent += int(res.get("sent", 0))
                        self.total_failed += int(res.get("failed", 0))
                        self.total_dead_letter += int(res.get("dead_letter", 0))
                        self.last_cycle_at = datetime.now(timezone.utc).isoformat()
                        self.last_error = None
                    except Exception as exc:
                        db.rollback()
                        self.last_error = redact_secrets(str(exc), s)[:300]
                        logger.warning("Outbox dispatcher cycle error: %s", self.last_error)
                    finally:
                        self.last_cycle_latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                        db.close()
                    self._stop_event.wait(self.poll_interval_seconds)

            self._thread = threading.Thread(target=_loop, name="paper-outbox-dispatcher", daemon=True)
            self._thread.start()
            return True

    def stop(self, timeout_sec: float = 5.0) -> None:
        with self._lock:
            self._stop_event.set()
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=timeout_sec)
            self._thread = None

    def metrics_snapshot(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "running": self._thread is not None and self._thread.is_alive(),
            "poll_interval_seconds": self.poll_interval_seconds,
            "batch_size": self.batch_size,
            "cycles": self.cycles,
            "total_dispatched": self.total_dispatched,
            "total_sent": self.total_sent,
            "total_failed": self.total_failed,
            "total_dead_letter": self.total_dead_letter,
            "overflow_dropped_count": get_outbox_overflow_dropped_count(),
            "last_cycle_latency_ms": self.last_cycle_latency_ms,
            "last_cycle_at": self.last_cycle_at,
            "last_error": self.last_error,
        }


_OUTBOX_DISPATCHER = PaperOutboxDispatcherWorker()


def get_paper_outbox_dispatcher() -> PaperOutboxDispatcherWorker:
    return _OUTBOX_DISPATCHER
