from datetime import time

from app.services.patterns.geometry import IST, CandleBar
from app.services.strategies.schemas import ResearchSignalRecord

_SESSION_CLOSE_IST = time(15, 30)


def update_signal_lifecycle(
    sig: ResearchSignalRecord,
    bar: CandleBar,
    bar_idx: int,
) -> dict | None:
    """Update active signal lifecycle (session-close expiration, TTL expiration)."""
    if sig.lifecycle_status not in ("GENERATED", "ACTIVE"):
        return None
    if bar.candle_close_time <= sig.available_at:
        return None

    close_ist = bar.candle_close_time.astimezone(IST)
    if close_ist.date() != sig.available_at.astimezone(IST).date() or close_ist.time() >= _SESSION_CLOSE_IST:
        sig.lifecycle_status = "EXPIRED"
        sig.expired_at = bar.candle_close_time
        return {
            "signal_uid": sig.signal_uid,
            "event_type": "EXPIRED",
            "event_timestamp": bar.candle_close_time,
            "previous_status": "ACTIVE",
            "new_status": "EXPIRED",
            "reason": "session_close_1530_ist",
        }

    if (bar_idx - sig.generated_bar_index) >= sig.ttl_bars:
        sig.lifecycle_status = "EXPIRED"
        sig.expired_at = bar.candle_close_time
        return {
            "signal_uid": sig.signal_uid,
            "event_type": "EXPIRED",
            "event_timestamp": bar.candle_close_time,
            "previous_status": "ACTIVE",
            "new_status": "EXPIRED",
            "reason": f"ttl_expired_after_{sig.ttl_bars}_bars",
        }

    return None
