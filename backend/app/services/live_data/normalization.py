from datetime import datetime, timezone
from typing import Any


def normalize_live_event_timestamps(
    *,
    exchange_timestamp: datetime | None,
    provider_timestamp: datetime | None = None,
    received_at: datetime | None = None,
) -> dict[str, Any]:
    """
    Preserve explicit causal timestamps without ever substituting received_at for a missing exchange_timestamp.
    Rejects future exchange timestamps (> received_at + 5s clock skew tolerance).
    """
    rec = received_at or datetime.now(timezone.utc)
    if rec.tzinfo is None:
        rec = rec.replace(tzinfo=timezone.utc)
    if exchange_timestamp is None:
        return {"valid": False, "reason": "MISSING_EXCHANGE_TIMESTAMP"}
    ex = exchange_timestamp if exchange_timestamp.tzinfo else exchange_timestamp.replace(tzinfo=timezone.utc)
    if (ex - rec).total_seconds() > 5.0:
        return {"valid": False, "reason": "FUTURE_EXCHANGE_TIMESTAMP"}
    prov = (
        provider_timestamp.replace(tzinfo=timezone.utc)
        if (provider_timestamp is not None and provider_timestamp.tzinfo is None)
        else provider_timestamp
    )
    persisted = datetime.now(timezone.utc)
    return {
        "valid": True,
        "exchange_timestamp": ex,
        "provider_timestamp": prov,
        "received_at": rec,
        "available_at": rec,
        "persisted_at": persisted,
    }
