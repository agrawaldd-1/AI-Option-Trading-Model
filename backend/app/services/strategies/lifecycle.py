from datetime import datetime, time, timezone

from app.services.patterns.geometry import IST, CandleBar
from app.services.strategies.schemas import ResearchSignalRecord


def parse_ist_cutoff(expiry_str: str) -> time:
    hh, mm = expiry_str.strip().split(":")
    return time(int(hh), int(mm))


def session_cutoff_utc_for(ts: datetime, strict_intraday_expiry_ist: str = "15:30") -> datetime:
    cutoff = parse_ist_cutoff(strict_intraday_expiry_ist)
    d_ist = ts.astimezone(IST).date()
    return datetime.combine(d_ist, cutoff, tzinfo=IST).astimezone(timezone.utc)


def update_signal_lifecycle(
    sig: ResearchSignalRecord,
    bar: CandleBar,
    bar_idx: int,
    strict_intraday_expiry_ist: str = "15:30",
) -> dict | None:
    """
    Update active signal lifecycle:
    1. Expire at the exact configured session cutoff on the signal's own session date
       even if the final session candle is missing.
    2. Structurally invalidate if original entry invalidation_level is breached on completed bar.
    3. Expire after configured ttl_bars.
    """
    if sig.lifecycle_status not in ("GENERATED", "ACTIVE"):
        return None
    if bar.candle_close_time <= sig.available_at:
        return None

    expiry_cutoff = parse_ist_cutoff(strict_intraday_expiry_ist)
    close_ist = bar.candle_close_time.astimezone(IST)
    sig_date_ist = sig.available_at.astimezone(IST).date()

    if close_ist.date() != sig_date_ist or close_ist.time() >= expiry_cutoff:
        cutoff_utc = session_cutoff_utc_for(sig.available_at, strict_intraday_expiry_ist)
        sig.lifecycle_status = "EXPIRED"
        sig.expired_at = cutoff_utc if close_ist.date() != sig_date_ist else bar.candle_close_time
        reason = (
            "session_boundary_crossed_missing_final_candle"
            if close_ist.date() != sig_date_ist
            else f"session_close_{strict_intraday_expiry_ist.replace(':', '')}_ist"
        )
        return {
            "signal_uid": sig.signal_uid,
            "event_type": "EXPIRED",
            "event_timestamp": sig.expired_at,
            "previous_status": "ACTIVE",
            "new_status": "EXPIRED",
            "reason": reason,
        }

    if sig.invalidation_level is not None:
        if sig.decision == "BUY_CE" and bar.close < sig.invalidation_level:
            sig.lifecycle_status = "INVALIDATED"
            sig.invalidated_at = bar.candle_close_time
            return {
                "signal_uid": sig.signal_uid,
                "event_type": "INVALIDATED",
                "event_timestamp": bar.candle_close_time,
                "previous_status": "ACTIVE",
                "new_status": "INVALIDATED",
                "reason": f"close_{bar.close}_below_invalidation_{sig.invalidation_level}",
            }
        if sig.decision == "BUY_PE" and bar.close > sig.invalidation_level:
            sig.lifecycle_status = "INVALIDATED"
            sig.invalidated_at = bar.candle_close_time
            return {
                "signal_uid": sig.signal_uid,
                "event_type": "INVALIDATED",
                "event_timestamp": bar.candle_close_time,
                "previous_status": "ACTIVE",
                "new_status": "INVALIDATED",
                "reason": f"close_{bar.close}_above_invalidation_{sig.invalidation_level}",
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
