from app.services.intraday_setups.base import SetupDetectionResult, SetupLifecycleEventRecord, SetupStatus
from app.services.patterns.geometry import IST, TIMEFRAME_SECONDS, CandleBar


def update_pending_setup(
    setup: SetupDetectionResult,
    bar: CandleBar,
    bars_since_detection: int,
    reset_at_session_close: bool = True,
    ambiguous_bar_policy: str = "MARK_AMBIGUOUS",
) -> SetupLifecycleEventRecord | None:
    """
    Causally evaluate a completed candle against a PENDING_CONFIRMATION setup.
    Enforces session-boundary expiration and explicit ambiguous-bar policy.
    """
    if setup.status != "PENDING_CONFIRMATION":
        return None
    if bar.candle_close_time <= setup.detected_at:
        return None

    prev_status = setup.status

    if setup.timeframe != "1d" and reset_at_session_close:
        if bar.timestamp.astimezone(IST).date() != setup.detected_at.astimezone(IST).date():
            setup.status = "EXPIRED"
            setup.expired_at = bar.candle_close_time
            return SetupLifecycleEventRecord(
                setup_key=(setup.setup_name, setup.detected_at),
                event_type="EXPIRED",
                event_timestamp=bar.timestamp,
                available_at=bar.candle_close_time,
                previous_status=prev_status,
                new_status="EXPIRED",
                evidence=["expired_at_session_boundary"],
            )

    expected_sec = TIMEFRAME_SECONDS.get(setup.timeframe)
    if setup.timeframe != "1d" and expected_sec and setup.origin_timestamp is not None:
        elapsed = round((bar.timestamp - setup.origin_timestamp).total_seconds() / expected_sec)
        if elapsed > bars_since_detection:
            setup.status = "EXPIRED"
            setup.expired_at = bar.candle_close_time
            return SetupLifecycleEventRecord(
                setup_key=(setup.setup_name, setup.detected_at),
                event_type="EXPIRED",
                event_timestamp=bar.timestamp,
                available_at=bar.candle_close_time,
                previous_status=prev_status,
                new_status="EXPIRED",
                evidence=["expired_on_missing_interval_gap"],
            )

    if bars_since_detection > setup.confirmation_window:
        setup.status = "EXPIRED"
        setup.expired_at = bar.candle_close_time
        return SetupLifecycleEventRecord(
            setup_key=(setup.setup_name, setup.detected_at),
            event_type="EXPIRED",
            event_timestamp=bar.timestamp,
            available_at=bar.candle_close_time,
            previous_status=prev_status,
            new_status="EXPIRED",
            evidence=[f"expired after {bars_since_detection} bars"],
        )

    conf_lvl = setup.confirmation_level
    inv_lvl = setup.invalidation_level
    confirm_hit = False
    invalid_hit = False

    if setup.direction == "BULLISH":
        if conf_lvl is not None:
            confirm_hit = bar.close >= conf_lvl
        if inv_lvl is not None:
            invalid_hit = bar.close < inv_lvl
    elif setup.direction == "BEARISH":
        if conf_lvl is not None:
            confirm_hit = bar.close <= conf_lvl
        if inv_lvl is not None:
            invalid_hit = bar.close > inv_lvl

    new_status: SetupStatus | None = None
    ev_type: str | None = None
    ev: list[str] = []

    if confirm_hit and invalid_hit:
        new_status = "INVALIDATED"
        ev_type = "INVALIDATED"
        ev.append(f"ambiguous_bar_resolved_to=INVALIDATED (policy={ambiguous_bar_policy})")
    elif invalid_hit:
        new_status = "INVALIDATED"
        ev_type = "INVALIDATED"
        ev.append(f"close={bar.close:.2f} breached invalidation={inv_lvl:.2f}")
    elif confirm_hit:
        new_status = "CONFIRMED"
        ev_type = "CONFIRMED"
        ev.append(f"close={bar.close:.2f} confirmed setup at level={conf_lvl:.2f}")
    elif bars_since_detection >= setup.confirmation_window:
        new_status = "EXPIRED"
        ev_type = "EXPIRED"
        ev.append(f"expired after {bars_since_detection} bars without confirmation")

    if new_status is None or ev_type is None:
        return None

    setup.status = new_status
    if new_status == "CONFIRMED":
        setup.confirmed_at = bar.candle_close_time
    elif new_status == "INVALIDATED":
        setup.invalidated_at = bar.candle_close_time
    elif new_status == "EXPIRED":
        setup.expired_at = bar.candle_close_time

    return SetupLifecycleEventRecord(
        setup_key=(setup.setup_name, setup.detected_at),
        event_type=ev_type,
        event_timestamp=bar.timestamp,
        available_at=bar.candle_close_time,
        previous_status=prev_status,
        new_status=new_status,
        evidence=ev,
    )
