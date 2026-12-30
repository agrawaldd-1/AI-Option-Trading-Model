import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.risk import require_risk_auth
from app.core.config import get_settings
from app.db.session import get_db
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
