import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.live_data import BrokerTokenSession


def mask_token(token: str | None) -> str | None:
    if not token:
        return None
    if len(token) <= 8:
        return "****"
    return f"{token[:4]}...{token[-4:]}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_active_token_session(db: Session, provider: str = "fyers") -> BrokerTokenSession | None:
    sess = db.execute(
        select(BrokerTokenSession)
        .where(BrokerTokenSession.provider == provider, BrokerTokenSession.status == "AUTHENTICATED")
        .order_by(BrokerTokenSession.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if sess is not None and sess.expires_at is not None:
        exp = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) >= exp:
            sess.status = "EXPIRED"
            db.commit()
            return None
    return sess


def store_authenticated_token(
    db: Session,
    *,
    state_nonce: str,
    access_token: str,
    plan_tier: str = "STANDARD",
    ttl_hours: int = 24,
) -> BrokerTokenSession:
    sess = db.execute(
        select(BrokerTokenSession).where(BrokerTokenSession.state_nonce == state_nonce).limit(1)
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if sess is None:
        sess = BrokerTokenSession(provider="fyers", state_nonce=state_nonce)
        db.add(sess)
    sess.status = "AUTHENTICATED"
    sess.token_hash = hash_token(access_token)
    sess.access_token_masked = mask_token(access_token)
    sess.plan_tier = plan_tier
    sess.permissions_json = {"market_data_read_only": True, "order_execution": False}
    sess.expires_at = now + timedelta(hours=ttl_hours)
    sess.revoked_at = None
    db.commit()
    db.refresh(sess)
    return sess


def revoke_active_sessions(db: Session, provider: str = "fyers") -> int:
    rows = list(
        db.execute(
            select(BrokerTokenSession).where(
                BrokerTokenSession.provider == provider,
                BrokerTokenSession.status.in_(("AUTHENTICATED", "PENDING_AUTH")),
            )
        )
        .scalars()
        .all()
    )
    now = datetime.now(timezone.utc)
    for r in rows:
        r.status = "REVOKED"
        r.revoked_at = now
    db.commit()
    return len(rows)
