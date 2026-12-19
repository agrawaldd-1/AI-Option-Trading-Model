from app.services.market_structure.base import MarketZoneRecord, ZoneEventRecord
from app.services.patterns.geometry import CandleBar


def update_zone_on_bar(
    zone: MarketZoneRecord,
    bar: CandleBar,
    bar_idx: int,
) -> ZoneEventRecord | None:
    """
    Causally update a zone's touch count, FVG fill %, invalidation, or expiration on bar_idx.
    Never modifies zones before bar.candle_close_time > zone.available_at.
    """
    if zone.status in ("INVALIDATED", "EXPIRED", "FILLED"):
        return None
    if bar.candle_close_time <= zone.available_at:
        return None

    prev_status = zone.status

    # Age expiration
    if (bar_idx - zone.created_bar_index) >= zone.max_age_bars:
        zone.status = "EXPIRED"
        zone.expired_at = bar.candle_close_time
        return ZoneEventRecord(
            zone_uid=zone.uid,
            event_type="EXPIRED",
            event_timestamp=bar.timestamp,
            available_at=bar.candle_close_time,
            previous_status=prev_status,
            new_status="EXPIRED",
            fill_percentage=zone.fill_percentage,
            evidence=[f"expired after {bar_idx - zone.created_bar_index} bars"],
        )

    is_fvg = zone.zone_type in ("BULLISH_FVG", "BEARISH_FVG")
    span = max(zone.zone_high - zone.zone_low, 1e-6)

    # Invalidation check (closing price breach beyond invalidation boundary)
    if zone.direction == "BULLISH" and bar.close < zone.invalidation_level:
        zone.status = "INVALIDATED"
        zone.invalidated_at = bar.candle_close_time
        if is_fvg:
            zone.fill_percentage = 100.0
            zone.unfilled_high = None
            zone.unfilled_low = None
        return ZoneEventRecord(
            zone_uid=zone.uid,
            event_type="INVALIDATED",
            event_timestamp=bar.timestamp,
            available_at=bar.candle_close_time,
            previous_status=prev_status,
            new_status="INVALIDATED",
            fill_percentage=zone.fill_percentage,
            evidence=[f"close={bar.close:.2f} < invalidation={zone.invalidation_level:.2f}"],
        )

    if zone.direction == "BEARISH" and bar.close > zone.invalidation_level:
        zone.status = "INVALIDATED"
        zone.invalidated_at = bar.candle_close_time
        if is_fvg:
            zone.fill_percentage = 100.0
            zone.unfilled_high = None
            zone.unfilled_low = None
        return ZoneEventRecord(
            zone_uid=zone.uid,
            event_type="INVALIDATED",
            event_timestamp=bar.timestamp,
            available_at=bar.candle_close_time,
            previous_status=prev_status,
            new_status="INVALIDATED",
            fill_percentage=zone.fill_percentage,
            evidence=[f"close={bar.close:.2f} > invalidation={zone.invalidation_level:.2f}"],
        )

    # Overlap / touch / FVG fill check
    overlaps = bar.low <= zone.zone_high and bar.high >= zone.zone_low
    if not overlaps:
        return None

    zone.touch_count += 1
    if zone.first_touch_at is None:
        zone.first_touch_at = bar.candle_close_time
    zone.last_touch_at = bar.candle_close_time

    if is_fvg:
        if zone.direction == "BULLISH":
            penetration = max(0.0, zone.zone_high - max(bar.low, zone.zone_low))
            new_fill = min(100.0, round((penetration / span) * 100.0, 2))
            if new_fill > zone.fill_percentage:
                zone.fill_percentage = new_fill
                zone.unfilled_high = round(min(zone.zone_high, max(bar.low, zone.zone_low)), 4)
        else:
            penetration = max(0.0, min(bar.high, zone.zone_high) - zone.zone_low)
            new_fill = min(100.0, round((penetration / span) * 100.0, 2))
            if new_fill > zone.fill_percentage:
                zone.fill_percentage = new_fill
                zone.unfilled_low = round(max(zone.zone_low, min(bar.high, zone.zone_high)), 4)

        if zone.fill_percentage >= 99.99:
            zone.fill_percentage = 100.0
            zone.status = "FILLED"
            zone.unfilled_high = None
            zone.unfilled_low = None
            ev_type = "FILLED"
        else:
            zone.status = "PARTIALLY_FILLED"
            ev_type = "PARTIALLY_FILLED"
        return ZoneEventRecord(
            zone_uid=zone.uid,
            event_type=ev_type,
            event_timestamp=bar.timestamp,
            available_at=bar.candle_close_time,
            previous_status=prev_status,
            new_status=zone.status,
            fill_percentage=zone.fill_percentage,
            evidence=[f"fvg_fill_pct={zone.fill_percentage:.2f}"],
        )

    if zone.status == "ACTIVE":
        zone.status = "TESTED"
        return ZoneEventRecord(
            zone_uid=zone.uid,
            event_type="TESTED",
            event_timestamp=bar.timestamp,
            available_at=bar.candle_close_time,
            previous_status=prev_status,
            new_status="TESTED",
            fill_percentage=zone.fill_percentage,
            evidence=[f"touch_count={zone.touch_count}"],
        )
    return ZoneEventRecord(
        zone_uid=zone.uid,
        event_type="TOUCHED",
        event_timestamp=bar.timestamp,
        available_at=bar.candle_close_time,
        previous_status=prev_status,
        new_status=zone.status,
        fill_percentage=zone.fill_percentage,
        evidence=[f"touch_count={zone.touch_count}"],
    )
