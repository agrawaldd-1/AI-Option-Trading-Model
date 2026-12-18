from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.services.patterns.base import ConfirmationStatus, PatternDetectionResult
from app.services.patterns.geometry import CandleBar


@dataclass
class LifecycleEventRecord:
    pattern_key: tuple[str, datetime]  # (pattern_name, pattern_end_timestamp)
    event_type: str  # DETECTED, CONFIRMED, INVALIDATED, EXPIRED
    event_timestamp: datetime
    available_at: datetime
    previous_status: str | None
    new_status: ConfirmationStatus
    evidence: list[str]


def update_pending_pattern(
    pattern: PatternDetectionResult,
    bar: CandleBar,
    bars_since_detection: int,
    same_candle_conflict_policy: str = "INVALIDATED",
) -> LifecycleEventRecord | None:
    """
    Evaluate a single subsequent completed candle against a PENDING_CONFIRMATION pattern.
    Deterministic, causal, and does not assume intrabar price order.
    """
    if pattern.confirmation_status != "PENDING_CONFIRMATION":
        return None
    if bar.candle_close_time <= pattern.detected_at:
        return None

    confirm_hit = False
    invalid_hit = False

    if pattern.direction == "BULLISH":
        confirm_hit = bar.close > pattern.confirmation_level
        invalid_hit = bar.close < pattern.invalidation_level
    elif pattern.direction == "BEARISH":
        confirm_hit = bar.close < pattern.confirmation_level
        invalid_hit = bar.close > pattern.invalidation_level
    else:
        # Neutral patterns allow directional breakout confirmation above pattern_high or below pattern_low
        confirm_hit = bar.close > pattern.pattern_high or bar.close < pattern.pattern_low
        invalid_hit = False

    prev_status = pattern.confirmation_status
    new_status: ConfirmationStatus | None = None
    event_type: str | None = None
    ev: list[str] = []

    if confirm_hit and invalid_hit:
        new_status = "INVALIDATED" if same_candle_conflict_policy == "INVALIDATED" else "CONFIRMED"
        event_type = new_status
        ev.append(f"same_candle_conflict_resolved_to={new_status}")
    elif invalid_hit:
        new_status = "INVALIDATED"
        event_type = "INVALIDATED"
        ev.append(f"close={bar.close:.2f} breached invalidation={pattern.invalidation_level:.2f}")
    elif confirm_hit:
        new_status = "CONFIRMED"
        event_type = "CONFIRMED"
        ev.append(f"close={bar.close:.2f} broke confirmation_level")
    elif bars_since_detection >= pattern.confirmation_window:
        new_status = "EXPIRED"
        event_type = "EXPIRED"
        ev.append(f"expired after {bars_since_detection} bars without confirmation")

    if new_status is None or event_type is None:
        return None

    pattern.confirmation_status = new_status
    if new_status == "CONFIRMED":
        pattern.confirmed_at = bar.candle_close_time
    elif new_status == "INVALIDATED":
        pattern.invalidated_at = bar.candle_close_time

    return LifecycleEventRecord(
        pattern_key=(pattern.pattern_name, pattern.pattern_end_timestamp),
        event_type=event_type,
        event_timestamp=bar.timestamp,
        available_at=bar.candle_close_time,
        previous_status=prev_status,
        new_status=new_status,
        evidence=ev,
    )
