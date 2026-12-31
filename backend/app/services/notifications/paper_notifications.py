from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.paper_trading import PaperNotificationOutbox
from app.services.notifications.telegram import (
    TelegramNotifier,
    get_telegram_notifier,
    redact_secrets,
)

IST = ZoneInfo("Asia/Kolkata")

PAPER_NOTIFICATION_EVENTS: tuple[str, ...] = (
    "PAPER_ENTRY_FILLED",
    "PAPER_EXIT_FILLED",
    "PAPER_EXIT_PENDING",
    "PAPER_UNRESOLVED_EXPOSURE",
    "PAPER_SESSION_AUTHORIZED",
    "PAPER_SESSION_REVOKED",
    "PAPER_ENTRY_CUTOFF_REACHED",
    "PAPER_MANDATORY_SQUARE_OFF",
    "PAPER_KILL_SWITCH_HALT",
    "PAPER_RECONCILIATION_FAILED",
    "PAPER_STALE_FEED_OR_DISCONNECT",
    "PAPER_DAILY_REPORT",
)


def format_paper_telegram_event(event_type: str, payload: dict[str, Any] | None = None) -> str:
    """Format a paper-only Telegram notification message with explicit execution-disabled banner."""
    p = payload or {}
    now_ist = datetime.now(timezone.utc).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")
    header = [
        f"NIFTY AI — {event_type.replace('_', ' ')}",
        "PAPER TRADING ONLY | Real Execution: DISABLED",
        f"Time: {p.get('time_ist') or now_ist}",
    ]
    if event_type == "PAPER_ENTRY_FILLED":
        header.extend(
            [
                f"Account: {p.get('account_uid', 'PAPER_DEFAULT')}",
                f"Contract: {p.get('contract_symbol')} ({p.get('direction')})",
                f"Qty: {p.get('fill_qty')} | Fill: {p.get('fill_price')}",
                f"Cost Basis: {p.get('cost_basis_inr')} | Charges: {p.get('entry_charges_inr')}",
                f"SL: {p.get('stop_loss_price')} | Target: {p.get('target_price')}",
            ]
        )
        return "\n".join(header)
    if event_type == "PAPER_EXIT_FILLED":
        header.extend(
            [
                f"Account: {p.get('account_uid', 'PAPER_DEFAULT')}",
                f"Contract: {p.get('contract_symbol')} | Reason: {p.get('exit_reason')}",
                f"Qty: {p.get('fill_qty')} | Exit Fill: {p.get('fill_price')}",
                f"Gross P&L: {p.get('gross_pnl_inr')} | Charges: {p.get('total_trade_charges_inr')}",
                f"Net P&L: {p.get('net_pnl_inr')}",
            ]
        )
        return "\n".join(header)
    if event_type == "PAPER_DAILY_REPORT":
        header.extend(
            [
                f"Date: {p.get('session_date_ist')} | Status: {p.get('session_status')}",
                f"Equity: {p.get('closing_equity_inr')} (Open: {p.get('opening_capital_inr')})",
                f"Trades: {p.get('completed_trades')} | Win Rate: {p.get('win_rate') if p.get('win_rate') is not None else 'Unavailable (0 trades)'}",
                f"Net P&L: {p.get('net_realized_pnl_inr')} | Charges: {p.get('total_charges_inr')}",
                f"Unresolved: {p.get('unresolved_positions_count', 0)} | Recon: {p.get('reconciliation_status')}",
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
) -> PaperNotificationOutbox | None:
    """
    Idempotently persist a secret-redacted paper trading notification into
    paper_notification_outbox. Never raises on duplicate dedup_key.
    """
    s = settings or get_settings()
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    msg_text = redact_secrets(format_paper_telegram_event(event_type, payload), s)[:4000]
    safe_payload = {k: redact_secrets(str(v), s) if isinstance(v, str) else v for k, v in (payload or {}).items()}

    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = (
            pg_insert(PaperNotificationOutbox)
            .values(
                outbox_uid=f"pnot_{uuid.uuid4().hex[:16]}",
                dedup_key=dedup_key,
                account_uid=account_uid,
                event_type=event_type,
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
        db.commit()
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
                    message_text=msg_text,
                    payload_json=safe_payload,
                    status="PENDING",
                    attempts=0,
                    max_attempts=max(1, int(max_attempts)),
                    created_at=now,
                    updated_at=now,
                )
            )
            db.commit()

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
) -> dict[str, Any]:
    """
    Deliver pending/retryable paper notifications with exponential backoff,
    deduplication, and restart-safe outbox persistence.
    """
    s = settings or get_settings()
    if not s.TELEGRAM_ALERTS_ENABLED:
        return {"dispatched": 0, "sent": 0, "failed": 0, "reason": "TELEGRAM_ALERTS_DISABLED"}

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    n = notifier or get_telegram_notifier()

    q = (
        select(PaperNotificationOutbox)
        .where(
            PaperNotificationOutbox.status.in_(("PENDING", "FAILED_RETRYABLE")),
            or_(PaperNotificationOutbox.next_retry_at.is_(None), PaperNotificationOutbox.next_retry_at <= now),
        )
        .order_by(PaperNotificationOutbox.id.asc())
        .limit(max(1, int(limit)))
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)

    rows = list(db.execute(q).scalars().all())
    sent_cnt = 0
    failed_cnt = 0
    for row in rows:
        res = n.send_message(row.message_text, dedup_key=row.dedup_key, force=True)
        row.attempts += 1
        row.updated_at = now
        if res.get("sent"):
            row.status = "SENT"
            row.sent_at = now
            row.last_error = None
            sent_cnt += 1
        else:
            err = redact_secrets(str(res.get("reason") or "SEND_FAILED"), s)[:500]
            row.last_error = err
            if row.attempts >= row.max_attempts:
                row.status = "DEAD_LETTER"
            else:
                backoff_sec = min(60, 5 * (2 ** row.attempts))
                row.status = "FAILED_RETRYABLE"
                row.next_retry_at = now + timedelta(seconds=backoff_sec)
            failed_cnt += 1

    db.commit()
    return {"dispatched": len(rows), "sent": sent_cnt, "failed": failed_cnt}
