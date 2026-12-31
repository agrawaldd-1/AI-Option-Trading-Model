from collections import deque
import hmac
import threading
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.risk import require_risk_auth
from app.core.config import get_settings
from app.db.session import get_db
from app.models.paper_trading import PaperNotificationOutbox
from app.services.notifications.paper_notifications import (
    dispatch_pending_paper_notifications,
    get_paper_outbox_dispatcher,
)
from app.services.notifications.telegram import (
    format_telegram_event,
    get_telegram_notifier,
    handle_telegram_command,
)

router = APIRouter(prefix="/notifications", tags=["Notifications & Monitoring"])

_SEEN_UPDATES_LOCK = threading.Lock()
_SEEN_UPDATES_QUEUE: deque[int] = deque(maxlen=1000)
_SEEN_UPDATES_SET: set[int] = set()


def _record_update_id_if_new(update_id: Any) -> bool:
    """Return True if update_id is new (or absent), False if duplicate."""
    if update_id is None:
        return True
    try:
        uid = int(update_id)
    except (TypeError, ValueError):
        return True
    with _SEEN_UPDATES_LOCK:
        if uid in _SEEN_UPDATES_SET:
            return False
        if len(_SEEN_UPDATES_QUEUE) == _SEEN_UPDATES_QUEUE.maxlen:
            evicted = _SEEN_UPDATES_QUEUE.popleft()
            _SEEN_UPDATES_SET.discard(evicted)
        _SEEN_UPDATES_QUEUE.append(uid)
        _SEEN_UPDATES_SET.add(uid)
        return True


class SmokeTestRequest(BaseModel):
    message: str | None = None


@router.get("/telegram/status", dependencies=[Depends(require_risk_auth)])
def telegram_status() -> dict[str, Any]:
    snap = get_telegram_notifier().status_snapshot()
    snap["outbox_dispatcher"] = get_paper_outbox_dispatcher().metrics_snapshot()
    return snap


@router.post("/telegram/smoke-test", dependencies=[Depends(require_risk_auth)])
def telegram_smoke_test(body: SmokeTestRequest | None = None) -> dict[str, Any]:
    notifier = get_telegram_notifier()
    s = get_settings()
    if not s.TELEGRAM_BOT_TOKEN or not s.TELEGRAM_CHAT_ID:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured.",
        )
    text = (body.message if body and body.message else None) or format_telegram_event(
        "PRE_MARKET_READINESS",
        {
            "status": "SMOKE_TEST",
            "live_trading_enabled": s.LIVE_TRADING_ENABLED,
            "fyers_data_enabled": s.FYERS_DATA_ENABLED,
        },
    )
    return notifier.send_message(text, force=True)


@router.post("/telegram/webhook")
def telegram_webhook(
    update: dict[str, Any],
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s = get_settings()
    if not s.TELEGRAM_WEBHOOK_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TELEGRAM_WEBHOOK_SECRET is required for webhook authentication.",
        )
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
        x_telegram_bot_api_secret_token, s.TELEGRAM_WEBHOOK_SECRET
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret.")
    if not _record_update_id_if_new(update.get("update_id")):
        return {"ok": True, "duplicate_update": True}
    msg = update.get("message") or update.get("edited_message") or {}
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    chat_id = chat.get("id")
    sender_id = sender.get("id")
    chat_type = chat.get("type")
    text = msg.get("text") or ""
    if chat_id is None:
        return {"ok": True, "ignored": True}
    notifier = get_telegram_notifier()
    res = handle_telegram_command(
        db,
        chat_id=chat_id,
        text=text,
        sender_id=sender_id,
        chat_type=chat_type,
        enforce_rate_limit=True,
        settings=s,
        notifier=notifier,
    )
    if not res.get("authorized"):
        return {"ok": False, "authorized": False}
    if res.get("reply"):
        notifier.send_message(res["reply"], chat_id=str(chat_id), force=True)
    return {"ok": True, "authorized": True, "command": res.get("command")}


@router.get("/paper/outbox", dependencies=[Depends(require_risk_auth)])
def get_paper_notification_outbox(
    account_uid: str | None = Query(default=None),
    status_filter: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = select(PaperNotificationOutbox)
    if account_uid:
        q = q.where(PaperNotificationOutbox.account_uid == account_uid)
    if status_filter:
        q = q.where(PaperNotificationOutbox.status == status_filter)
    rows = list(db.execute(q.order_by(PaperNotificationOutbox.id.desc()).limit(limit)).scalars().all())
    return {
        "dispatcher_health": get_paper_outbox_dispatcher().metrics_snapshot(),
        "items": [
            {
                "outbox_uid": r.outbox_uid,
                "dedup_key": r.dedup_key,
                "account_uid": r.account_uid,
                "event_type": r.event_type,
                "priority": r.priority,
                "status": r.status,
                "attempts": r.attempts,
                "max_attempts": r.max_attempts,
                "claimed_by": r.claimed_by,
                "last_error": r.last_error,
                "sent_at": r.sent_at,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.post("/paper/dispatch", dependencies=[Depends(require_risk_auth)])
def post_dispatch_paper_notifications(
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return dispatch_pending_paper_notifications(db, limit=limit)
