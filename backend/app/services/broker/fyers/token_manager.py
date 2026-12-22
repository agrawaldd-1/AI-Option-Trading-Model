import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import BrokerTokenSession


def mask_token(token: str | None) -> str | None:
    if not token:
        return None
    if len(token) <= 8:
        return "****"
    return f"{token[:4]}...{token[-4:]}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _derive_keys(secret_key: str) -> tuple[bytes, bytes]:
    enc_key = hashlib.sha256(f"fyers-token-enc:{secret_key}".encode("utf-8")).digest()
    mac_key = hashlib.sha256(f"fyers-token-mac:{secret_key}".encode("utf-8")).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    blocks: list[bytes] = []
    counter = 0
    while sum(len(b) for b in blocks) < length:
        blocks.append(hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest())
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_token(token: str, settings: Settings | None = None) -> str:
    s = settings or get_settings()
    enc_key, mac_key = _derive_keys(s.SECRET_KEY)
    nonce = secrets.token_bytes(16)
    pt = token.encode("utf-8")
    ks = _keystream(enc_key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    return "v1:" + ":".join(
        base64.urlsafe_b64encode(part).decode("ascii") for part in (nonce, ct, tag)
    )


def decrypt_token(blob: str | None, settings: Settings | None = None) -> str | None:
    if not blob:
        return None
    parts = blob.split(":")
    if len(parts) != 4 or parts[0] != "v1":
        raise ValueError("INVALID_ENCRYPTED_TOKEN_FORMAT")
    s = settings or get_settings()
    enc_key, mac_key = _derive_keys(s.SECRET_KEY)
    nonce = base64.urlsafe_b64decode(parts[1])
    ct = base64.urlsafe_b64decode(parts[2])
    tag = base64.urlsafe_b64decode(parts[3])
    expected_tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("ENCRYPTED_TOKEN_INTEGRITY_FAILED")
    ks = _keystream(enc_key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks))
    return pt.decode("utf-8")


def _extract_jwt_expiry(token: str) -> datetime | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        exp = payload.get("exp")
        if isinstance(exp, (int, float)):
            return datetime.fromtimestamp(float(exp), tz=timezone.utc)
    except Exception:
        return None
    return None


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
            sess.encrypted_token = None
            db.commit()
            return None
    return sess


def has_revoked_latest_session(db: Session, provider: str = "fyers") -> bool:
    latest = db.execute(
        select(BrokerTokenSession)
        .where(
            BrokerTokenSession.provider == provider,
            BrokerTokenSession.status.in_(("AUTHENTICATED", "REVOKED", "EXPIRED")),
        )
        .order_by(BrokerTokenSession.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return latest is not None and latest.status in ("REVOKED", "EXPIRED")


def get_active_access_token(
    db: Session,
    settings: Settings | None = None,
    provider: str = "fyers",
) -> str | None:
    s = settings or get_settings()
    sess = get_active_token_session(db, provider=provider)
    if sess is not None and sess.encrypted_token:
        return decrypt_token(sess.encrypted_token, settings=s)
    if has_revoked_latest_session(db, provider=provider):
        return None
    env_tok = s.FYERS_ACCESS_TOKEN.strip()
    return env_tok or None


def store_authenticated_token(
    db: Session,
    *,
    state_nonce: str,
    access_token: str,
    plan_tier: str = "STANDARD",
    ttl_hours: int = 24,
    expires_at: datetime | None = None,
    settings: Settings | None = None,
) -> BrokerTokenSession:
    s = settings or get_settings()
    sess = db.execute(
        select(BrokerTokenSession).where(BrokerTokenSession.state_nonce == state_nonce).limit(1)
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if sess is None:
        sess = BrokerTokenSession(provider="fyers", state_nonce=state_nonce)
        db.add(sess)
    jwt_exp = _extract_jwt_expiry(access_token)
    sess.status = "AUTHENTICATED"
    sess.token_hash = hash_token(access_token)
    sess.encrypted_token = encrypt_token(access_token, settings=s)
    sess.access_token_masked = mask_token(access_token)
    sess.plan_tier = plan_tier
    sess.permissions_json = {"market_data_read_only": True, "order_execution": False}
    sess.expires_at = expires_at or jwt_exp or (now + timedelta(hours=ttl_hours))
    sess.last_error = None
    sess.revoked_at = None
    db.commit()
    db.refresh(sess)
    return sess


def revoke_active_sessions(db: Session, provider: str = "fyers") -> int:
    rows = list(
        db.execute(
            select(BrokerTokenSession).where(
                BrokerTokenSession.provider == provider,
                BrokerTokenSession.status.in_(("AUTHENTICATED", "PENDING_AUTH", "CONSUMING")),
            )
        )
        .scalars()
        .all()
    )
    now = datetime.now(timezone.utc)
    for r in rows:
        r.status = "REVOKED"
        r.encrypted_token = None
        r.revoked_at = now
    db.commit()
    return len(rows)
