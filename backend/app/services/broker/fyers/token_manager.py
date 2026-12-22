import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import BrokerTokenSession

_INSECURE_DEFAULTS = frozenset(
    {
        "",
        "dev-only-change-before-production",
        "dev-risk-operator-key-change-me",
        "change-me",
    }
)


def mask_token(token: str | None) -> str | None:
    if not token:
        return None
    if len(token) <= 8:
        return "****"
    return f"{token[:4]}...{token[-4:]}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _resolve_fernet(settings: Settings | None = None) -> Fernet:
    s = settings or get_settings()
    raw_key = s.FYERS_TOKEN_ENCRYPTION_KEY.strip()
    if raw_key in _INSECURE_DEFAULTS or len(raw_key) < 32 or raw_key == s.SECRET_KEY:
        raise ValueError(
            "INSECURE_OR_MISSING_FYERS_TOKEN_ENCRYPTION_KEY: Set a dedicated >=32-char FYERS_TOKEN_ENCRYPTION_KEY."
        )
    try:
        return Fernet(raw_key.encode("ascii"))
    except Exception:
        derived = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
        return Fernet(derived)


def encrypt_token(token: str, settings: Settings | None = None) -> str:
    fernet = _resolve_fernet(settings)
    ct = fernet.encrypt(token.encode("utf-8")).decode("ascii")
    return f"v2:{ct}"


def decrypt_token(blob: str | None, settings: Settings | None = None) -> str | None:
    if not blob:
        return None
    if not blob.startswith("v2:"):
        raise ValueError("UNSUPPORTED_OR_LEGACY_TOKEN_FORMAT")
    fernet = _resolve_fernet(settings)
    try:
        return fernet.decrypt(blob[3:].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("ENCRYPTED_TOKEN_INTEGRITY_FAILED") from exc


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
    now = datetime.now(timezone.utc)
    jwt_exp = _extract_jwt_expiry(access_token)
    enc_blob = encrypt_token(access_token, settings=s)
    exp_at = expires_at or jwt_exp or (now + timedelta(hours=ttl_hours))

    # Atomic conditional transition: only CONSUMING -> AUTHENTICATED succeeds.
    # If disconnect_fyers revoked the session while auth-code exchange was in flight,
    # this updates 0 rows and refuses to reactivate the revoked session.
    updated_id = db.execute(
        update(BrokerTokenSession)
        .where(
            BrokerTokenSession.state_nonce == state_nonce,
            BrokerTokenSession.status == "CONSUMING",
        )
        .values(
            status="AUTHENTICATED",
            token_hash=hash_token(access_token),
            encrypted_token=enc_blob,
            access_token_masked=mask_token(access_token),
            plan_tier=plan_tier,
            permissions_json={"market_data_read_only": True, "order_execution": False},
            expires_at=exp_at,
            last_error=None,
            revoked_at=None,
        )
        .returning(BrokerTokenSession.id)
    ).scalar_one_or_none()
    if updated_id is None:
        db.rollback()
        raise ValueError("SESSION_REVOKED_DURING_AUTH")
    db.commit()
    return db.execute(select(BrokerTokenSession).where(BrokerTokenSession.id == updated_id)).scalar_one()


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
