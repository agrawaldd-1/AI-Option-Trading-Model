from dataclasses import dataclass
from datetime import datetime

from app.services.patterns.base import ConfirmationStatus, PatternDetectionResult
from app.services.patterns.geometry import IST, TIMEFRAME_SECONDS, CandleBar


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
    confirmation_session_policy: str = "strict_same_session",
    missing_interval_policy: str = "expire_on_gap",
) -> LifecycleEventRecord | None:
    """
    Evaluate a single subsequent completed candle against a PENDING_CONFIRMATION pattern.
    Deterministic, causal, enforces session boundaries and missing-interval expiration.
    """
    if pattern.confirmation_status != "PENDING_CONFIRMATION":
        return None
    if bar.candle_close_time <= pattern.detected_at:
        return None

    prev_status = pattern.confirmation_status

    # Enforce intraday session boundary & missing interval policies before confirmation
    if pattern.timeframe != "1d":
        if (
            confirmation_session_policy == "strict_same_session"
            and bar.timestamp.astimezone(IST).date() != pattern.pattern_end_timestamp.astimezone(IST).date()
        ):
            pattern.confirmation_status = "EXPIRED"
            return LifecycleEventRecord(
                pattern_key=(pattern.pattern_name, pattern.pattern_end_timestamp),
                event_type="EXPIRED",
                event_timestamp=bar.timestamp,
                available_at=bar.candle_close_time,
                previous_status=prev_status,
                new_status="EXPIRED",
                evidence=["expired_at_session_boundary: intraday pattern cannot confirm across sessions"],
            )

        expected_sec = TIMEFRAME_SECONDS.get(pattern.timeframe)
        if expected_sec:
            elapsed_intervals = round((bar.timestamp - pattern.pattern_end_timestamp).total_seconds() / expected_sec)
            if missing_interval_policy == "expire_on_gap" and elapsed_intervals > bars_since_detection:
                pattern.confirmation_status = "EXPIRED"
                return LifecycleEventRecord(
                    pattern_key=(pattern.pattern_name, pattern.pattern_end_timestamp),
                    event_type="EXPIRED",
                    event_timestamp=bar.timestamp,
                    available_at=bar.candle_close_time,
                    previous_status=prev_status,
                    new_status="EXPIRED",
                    evidence=[
                        f"expired_on_missing_interval_gap: elapsed={elapsed_intervals} > seen_bars={bars_since_detection}"
                    ],
                )
            effective_elapsed = max(bars_since_detection, elapsed_intervals)
        else:
            effective_elapsed = bars_since_detection
    else:
        effective_elapsed = bars_since_detection

    if effective_elapsed > pattern.confirmation_window:
        pattern.confirmation_status = "EXPIRED"
        return LifecycleEventRecord(
            pattern_key=(pattern.pattern_name, pattern.pattern_end_timestamp),
            event_type="EXPIRED",
            event_timestamp=bar.timestamp,
            available_at=bar.candle_close_time,
            previous_status=prev_status,
            new_status="EXPIRED",
            evidence=[f"expired after elapsed_intervals={effective_elapsed} > window={pattern.confirmation_window}"],
        )

    confirm_hit = False
    invalid_hit = False

    if pattern.direction == "BULLISH":
        confirm_hit = bar.close > pattern.confirmation_level
        invalid_hit = bar.close < pattern.invalidation_level
    elif pattern.direction == "BEARISH":
        confirm_hit = bar.close < pattern.confirmation_level
        invalid_hit = bar.close > pattern.invalidation_level
    else:
        confirm_hit = bar.close > pattern.pattern_high or bar.close < pattern.pattern_low
        invalid_hit = False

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
        if pattern.direction == "NEUTRAL":
            b_dir = "BULLISH" if bar.close > pattern.pattern_high else "BEARISH"
            pattern.breakout_direction = b_dir
            ev.append(f"breakout_direction={b_dir}")
    elif effective_elapsed >= pattern.confirmation_window:
        new_status = "EXPIRED"
        event_type = "EXPIRED"
        ev.append(f"expired after {effective_elapsed} intervals without confirmation")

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
