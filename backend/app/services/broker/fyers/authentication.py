import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import BrokerTokenSession, LiveFeedHealth, LiveIngestionJob
from app.services.broker.fyers.token_manager import (
    _resolve_fernet,
    get_active_access_token,
    get_active_token_session,
    has_revoked_latest_session,
    revoke_active_sessions,
    store_authenticated_token,
)


def create_fyers_login_url(
    db: Session,
    settings: Settings | None = None,
    *,
    state_ttl_minutes: int = 10,
) -> dict[str, Any]:
    s = settings or get_settings()
    if not s.FYERS_CLIENT_ID or not s.FYERS_REDIRECT_URI:
        return {
            "configured": False,
            "login_url": None,
            "reason": "FYERS_CLIENT_ID and FYERS_REDIRECT_URI must be set in .env.",
        }
    now = datetime.now(timezone.utc)
    state_nonce = secrets.token_urlsafe(24)
    db.add(
        BrokerTokenSession(
            provider="fyers",
            state_nonce=state_nonce,
            status="PENDING_AUTH",
            plan_tier=s.FYERS_PLAN_TIER,
            permissions_json={"market_data_read_only": True, "order_execution": False},
            state_expires_at=now + timedelta(minutes=state_ttl_minutes),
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
    _resolve_fernet(s)
    now = datetime.now(timezone.utc)
    consumed_id = db.execute(
        update(BrokerTokenSession)
        .where(
            BrokerTokenSession.state_nonce == state,
            BrokerTokenSession.status == "PENDING_AUTH",
        )
        .values(status="CONSUMING")
        .returning(BrokerTokenSession.id)
    ).scalar_one_or_none()
    if consumed_id is None:
        db.rollback()
        raise ValueError("INVALID_OR_EXPIRED_OAUTH_STATE")
    db.commit()

    sess_row = db.execute(select(BrokerTokenSession).where(BrokerTokenSession.id == consumed_id)).scalar_one()
    if sess_row.state_expires_at is not None:
        exp = sess_row.state_expires_at if sess_row.state_expires_at.tzinfo else sess_row.state_expires_at.replace(tzinfo=timezone.utc)
        if now >= exp:
            sess_row.status = "EXPIRED"
            sess_row.last_error = "OAUTH_STATE_EXPIRED"
            db.commit()
            raise ValueError("INVALID_OR_EXPIRED_OAUTH_STATE")

    app_id_hash = hashlib.sha256(f"{s.FYERS_CLIENT_ID}:{s.FYERS_SECRET_KEY}".encode("utf-8")).hexdigest()
    client = http_client or httpx.Client(timeout=s.MARKET_DATA_REQUEST_TIMEOUT)
    try:
        resp = client.post(
            f"{s.FYERS_API_BASE_URL.rstrip('/')}/validate-authcode",
            json={"grant_type": "authorization_code", "appIdHash": app_id_hash, "code": auth_code},
        )
        data = resp.json()
    except Exception as exc:
        sess_row.status = "AUTH_FAILED"
        sess_row.last_error = f"FYERS_AUTH_CODE_EXCHANGE_ERROR:{exc.__class__.__name__}"
        db.commit()
        raise ValueError(sess_row.last_error) from exc

    if resp.status_code != 200 or data.get("s") != "ok" or not data.get("access_token"):
        sess_row.status = "AUTH_FAILED"
        sess_row.last_error = f"FYERS_AUTH_CODE_EXCHANGE_FAILED:{data.get('message', resp.status_code)}"
        db.commit()
        raise ValueError(sess_row.last_error)

    sess = store_authenticated_token(
        db,
        state_nonce=state,
        access_token=str(data["access_token"]),
        plan_tier=s.FYERS_PLAN_TIER,
        settings=s,
    )
    return {
        "authenticated": True,
        "status": sess.status,
        "access_token_masked": sess.access_token_masked,
        "expires_at": sess.expires_at.isoformat() if sess.expires_at else None,
        "permissions": sess.permissions_json,
    }


def verify_fyers_connectivity(
    db: Session,
    settings: Settings | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    from app.services.broker.fyers.client import get_fyers_client

    s = settings or get_settings()
    token = get_active_access_token(db, settings=s)
    if not s.FYERS_CLIENT_ID or not token:
        return {"connectivity_verified": False, "reason": "NO_ACTIVE_AUTHENTICATED_SESSION"}
    provider = get_fyers_client(db=db, http_client=http_client, settings=s)
    sess = get_active_token_session(db)
    now = datetime.now(timezone.utc)
    try:
        res = provider.validate_auth()
        if sess is not None:
            sess.last_verified_at = now
            sess.last_error = None
            db.commit()
        return {"connectivity_verified": True, "checked_at": res.get("checked_at"), "fy_id": res.get("fy_id")}
    except Exception as exc:
        if sess is not None:
            sess.last_error = str(exc)
            db.commit()
        return {"connectivity_verified": False, "reason": str(exc)}


def get_auth_status(db: Session, settings: Settings | None = None) -> dict[str, Any]:
    s = settings or get_settings()
    sess = get_active_token_session(db)
    revoked_latest = has_revoked_latest_session(db)
    env_token = bool(s.FYERS_ACCESS_TOKEN.strip()) and not revoked_latest
    credentials_configured = bool(s.FYERS_CLIENT_ID.strip() and s.FYERS_SECRET_KEY.strip())
    token_present = bool((sess is not None and sess.encrypted_token) or env_token)
    authenticated = bool(sess is not None or env_token)
    connectivity_verified = bool(sess is not None and sess.last_verified_at is not None)
    return {
        "provider": "fyers",
        "fyers_data_enabled": s.FYERS_DATA_ENABLED,
        "fyers_order_execution_enabled": False,
        "live_trading_enabled": False,
        "credentials_configured": credentials_configured,
        "token_present": token_present,
        "authenticated": authenticated,
        "connectivity_verified": connectivity_verified,
        "last_verified_at": sess.last_verified_at.isoformat() if (sess and sess.last_verified_at) else None,
        "session_status": sess.status if sess else ("ENV_TOKEN_PRESENT" if env_token else "DISCONNECTED"),
        "access_token_masked": sess.access_token_masked if sess else None,
        "expires_at": sess.expires_at.isoformat() if (sess and sess.expires_at) else None,
        "plan_tier": s.FYERS_PLAN_TIER,
    }


def disconnect_fyers(db: Session) -> dict[str, Any]:
    revoked = revoke_active_sessions(db)
    now = datetime.now(timezone.utc)
    running_jobs = list(db.execute(select(LiveIngestionJob).where(LiveIngestionJob.status == "RUNNING")).scalars().all())
    for job in running_jobs:
        job.status = "STOPPED"
        job.completed_at = now
        job.error_details = "STOPPED_ON_BROKER_DISCONNECT"
    if revoked > 0 or running_jobs:
        db.add(
            LiveFeedHealth(
                provider="fyers",
                feed_status="DISCONNECTED",
                ws_connected=False,
                recorded_at=now,
            )
        )
    db.commit()
    return {
        "disconnected": True,
        "revoked_sessions": revoked,
        "stopped_jobs": len(running_jobs),
        "authenticated": False,
        "connectivity_verified": False,
    }
