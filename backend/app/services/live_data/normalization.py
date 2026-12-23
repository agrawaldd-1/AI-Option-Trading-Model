from datetime import datetime, timezone
from typing import Any


def normalize_live_event_timestamps(
    *,
    exchange_timestamp: datetime | None,
    provider_timestamp: datetime | None = None,
    received_at: datetime | None = None,
    max_future_skew_seconds: float = 5.0,
) -> dict[str, Any]:
    """
    Preserve explicit causal timestamps without ever substituting received_at for a missing exchange_timestamp.
    Handles observed sub-second clock discrepancies explicitly with bounded tolerance:
    rejects > 5.0s future skew, and sets available_at = max(exchange_timestamp, received_at).
    """
    rec = received_at or datetime.now(timezone.utc)
    if rec.tzinfo is None:
        rec = rec.replace(tzinfo=timezone.utc)
    if exchange_timestamp is None:
        return {"valid": False, "reason": "MISSING_EXCHANGE_TIMESTAMP"}
    ex = exchange_timestamp if exchange_timestamp.tzinfo else exchange_timestamp.replace(tzinfo=timezone.utc)
    skew = (ex - rec).total_seconds()
    if skew > max_future_skew_seconds:
        return {"valid": False, "reason": "FUTURE_EXCHANGE_TIMESTAMP"}
    prov = (
        provider_timestamp.replace(tzinfo=timezone.utc)
        if (provider_timestamp is not None and provider_timestamp.tzinfo is None)
        else provider_timestamp
    )
    persisted = datetime.now(timezone.utc)
    causal_available_at = max(ex, rec)
    return {
        "valid": True,
        "exchange_timestamp": ex,
        "provider_timestamp": prov,
        "received_at": rec,
        "available_at": causal_available_at,
        "persisted_at": persisted,
        "clock_skew_seconds": round(skew, 3),
    }
