import hashlib
import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.live_data import ExpiredOptionsDownloadCheckpoint
from app.services.broker.fyers.rate_limiter import check_expired_fo_daily_quota


def record_expired_option_checkpoint(
    db: Session,
    *,
    expiry_date: date,
    symbol: str,
    payload_bytes: bytes,
    requests_used: int = 1,
) -> dict[str, Any]:
    quota = check_expired_fo_daily_quota(db)
    if not quota["quota_available"]:
        return {"status": "QUOTA_EXHAUSTED", **quota}
    c_hash = hashlib.sha256(payload_bytes).hexdigest()
    cp = ExpiredOptionsDownloadCheckpoint(
        checkpoint_uid=f"expcp_{uuid.uuid4().hex[:12]}",
        expiry_date=expiry_date,
        symbol=symbol,
        daily_requests_used=requests_used,
        content_hash=c_hash,
        status="COMPLETED",
        updated_at=datetime.now(timezone.utc),
    )
    db.add(cp)
    db.commit()
    return {"status": "RECORDED", "checkpoint_uid": cp.checkpoint_uid, "content_hash": c_hash, **quota}
