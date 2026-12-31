import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.risk import require_risk_auth
from app.core.config import get_settings
from app.db.session import get_db
from app.models.paper_trading import PaperNotificationOutbox
from app.services.notifications.paper_notifications import dispatch_pending_paper_notifications
from app.services.notifications.telegram import (
    format_telegram_event,
    get_telegram_notifier,
    handle_telegram_command,
)

router = APIRouter(prefix="/notifications", tags=["Notifications & Monitoring"])


class SmokeTestRequest(BaseModel):
    message: str | None = None


@router.get("/telegram/status", dependencies=[Depends(require_risk_auth)])
def telegram_status() -> dict[str, Any]:
    return get_telegram_notifier().status_snapshot()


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
    msg = update.get("message") or update.get("edited_message") or {}
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    text = msg.get("text") or ""
    if chat_id is None:
        return {"ok": True, "ignored": True}
    notifier = get_telegram_notifier()
    res = handle_telegram_command(db, chat_id=chat_id, text=text, settings=s, notifier=notifier)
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
        "items": [
            {
                "outbox_uid": r.outbox_uid,
                "dedup_key": r.dedup_key,
                "account_uid": r.account_uid,
                "event_type": r.event_type,
                "status": r.status,
                "attempts": r.attempts,
                "max_attempts": r.max_attempts,
                "last_error": r.last_error,
                "sent_at": r.sent_at,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    }


@router.post("/paper/dispatch", dependencies=[Depends(require_risk_auth)])
def post_dispatch_paper_notifications(
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return dispatch_pending_paper_notifications(db, limit=limit)
