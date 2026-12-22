import hashlib
import secrets
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import BrokerTokenSession
from app.services.broker.fyers.token_manager import (
    get_active_token_session,
    revoke_active_sessions,
    store_authenticated_token,
)


def create_fyers_login_url(db: Session, settings: Settings | None = None) -> dict[str, Any]:
    s = settings or get_settings()
    if not s.FYERS_CLIENT_ID or not s.FYERS_REDIRECT_URI:
        return {
            "configured": False,
            "login_url": None,
            "reason": "FYERS_CLIENT_ID and FYERS_REDIRECT_URI must be set in .env.",
        }
    state_nonce = secrets.token_urlsafe(24)
    db.add(
        BrokerTokenSession(
            provider="fyers",
            state_nonce=state_nonce,
            status="PENDING_AUTH",
            plan_tier=s.FYERS_PLAN_TIER,
            permissions_json={"market_data_read_only": True, "order_execution": False},
        )
    )
    db.commit()
    params = urlencode(
        {
            "client_id": s.FYERS_CLIENT_ID,
            "redirect_uri": s.FYERS_REDIRECT_URI,
            "response_type": "code",
            "state": state_nonce,
        }
    )
    base = s.FYERS_API_BASE_URL.rstrip("/")
    return {"configured": True, "login_url": f"{base}/generate-authcode?{params}", "state": state_nonce}


def exchange_fyers_auth_code(
    db: Session,
    *,
    auth_code: str,
    state: str,
    settings: Settings | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    s = settings or get_settings()
    if not s.FYERS_CLIENT_ID or not s.FYERS_SECRET_KEY:
        raise ValueError("FYERS_CLIENT_ID and FYERS_SECRET_KEY are required.")
    pending = db.execute(
        select(BrokerTokenSession).where(
            BrokerTokenSession.state_nonce == state,
            BrokerTokenSession.status == "PENDING_AUTH",
        )
    ).scalar_one_or_none()
    if pending is None:
        raise ValueError("INVALID_OR_EXPIRED_OAUTH_STATE")

    app_id_hash = hashlib.sha256(f"{s.FYERS_CLIENT_ID}:{s.FYERS_SECRET_KEY}".encode("utf-8")).hexdigest()
    client = http_client or httpx.Client(timeout=s.MARKET_DATA_REQUEST_TIMEOUT)
    resp = client.post(
        f"{s.FYERS_API_BASE_URL.rstrip('/')}/validate-authcode",
        json={"grant_type": "authorization_code", "appIdHash": app_id_hash, "code": auth_code},
    )
    data = resp.json()
    if resp.status_code != 200 or data.get("s") != "ok" or not data.get("access_token"):
        raise ValueError(f"FYERS_AUTH_CODE_EXCHANGE_FAILED:{data.get('message', resp.status_code)}")

    sess = store_authenticated_token(
        db,
        state_nonce=state,
        access_token=str(data["access_token"]),
        plan_tier=s.FYERS_PLAN_TIER,
    )
    return {
        "authenticated": True,
        "status": sess.status,
        "access_token_masked": sess.access_token_masked,
        "expires_at": sess.expires_at.isoformat() if sess.expires_at else None,
        "permissions": sess.permissions_json,
    }


def get_auth_status(db: Session, settings: Settings | None = None) -> dict[str, Any]:
    s = settings or get_settings()
    sess = get_active_token_session(db)
    env_configured = bool(s.FYERS_CLIENT_ID and s.FYERS_ACCESS_TOKEN)
    return {
        "provider": "fyers",
        "fyers_data_enabled": s.FYERS_DATA_ENABLED,
        "fyers_order_execution_enabled": False,
        "live_trading_enabled": False,
        "credentials_configured": bool(s.FYERS_CLIENT_ID),
        "authenticated": bool(sess is not None or env_configured),
        "session_status": sess.status if sess else ("ENV_TOKEN_PRESENT" if env_configured else "DISCONNECTED"),
        "access_token_masked": sess.access_token_masked if sess else None,
        "expires_at": sess.expires_at.isoformat() if (sess and sess.expires_at) else None,
        "plan_tier": s.FYERS_PLAN_TIER,
    }


def disconnect_fyers(db: Session) -> dict[str, Any]:
    revoked = revoke_active_sessions(db)
    return {"disconnected": True, "revoked_sessions": revoked, "authenticated": False}
