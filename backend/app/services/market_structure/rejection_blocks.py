from datetime import datetime

from app.services.market_structure.base import MarketZoneRecord, ZoneEventRecord
from app.services.market_structure.configuration import RejectionBlockConfig
from app.services.patterns.geometry import CandleBar


def detect_rejection_block_at_bar(
    bar: CandleBar,
    bar_idx: int,
    timeframe: str,
    high_levels: list[tuple[str, float, datetime]],
    low_levels: list[tuple[str, float, datetime]],
    cfg: RejectionBlockConfig,
) -> tuple[list[MarketZoneRecord], list[ZoneEventRecord]]:
    """
    V1 objective Rejection Block definition:
    Excursion into a previously available structural level with a strong rejection wick
    and closing-price recovery.
    """
    c_range = bar.high - bar.low
    if c_range <= 0:
        return [], []

    upper_wick = bar.high - max(bar.open, bar.close)
    lower_wick = min(bar.open, bar.close) - bar.low
    zones: list[MarketZoneRecord] = []
    events: list[ZoneEventRecord] = []

    if (lower_wick / c_range) >= cfg.min_rejection_wick_ratio:
        hit = next((lvl for lvl in low_levels if lvl[2] < bar.candle_close_time and bar.low <= lvl[1] < bar.close), None)
        if hit is not None:
            z_high = min(bar.open, bar.close) if cfg.zone_convention == "wick_range" else bar.high
            z_low = bar.low
            uid = f"REJECTION_BULLISH:{timeframe}:{bar.timestamp.isoformat()}"
            z = MarketZoneRecord(
                uid=uid,
                zone_type="REJECTION_BULLISH",
                direction="BULLISH",
                zone_high=round(z_high, 4),
                zone_low=round(z_low, 4),
                origin_start_timestamp=bar.timestamp,
                origin_end_timestamp=bar.timestamp,
                detected_at=bar.candle_close_time,
                confirmed_at=bar.candle_close_time,
                available_at=bar.candle_close_time,
                invalidation_level=round(z_low, 4),
                status="ACTIVE",
                created_bar_index=bar_idx,
                max_age_bars=cfg.max_age_bars,
                evidence=[f"rejected {hit[0]}={hit[1]:.2f}", f"lower_wick_ratio={lower_wick/c_range:.2f}"],
            )
            zones.append(z)
            events.append(
                ZoneEventRecord(
                    zone_uid=uid,
                    event_type="CREATED",
                    event_timestamp=bar.timestamp,
                    available_at=bar.candle_close_time,
                    previous_status=None,
                    new_status="ACTIVE",
                    fill_percentage=0.0,
                    evidence=z.evidence,
                )
            )

    if (upper_wick / c_range) >= cfg.min_rejection_wick_ratio:
        hit = next((lvl for lvl in high_levels if lvl[2] < bar.candle_close_time and bar.high >= lvl[1] > bar.close), None)
        if hit is not None:
            z_high = bar.high
            z_low = max(bar.open, bar.close) if cfg.zone_convention == "wick_range" else bar.low
            uid = f"REJECTION_BEARISH:{timeframe}:{bar.timestamp.isoformat()}"
            z = MarketZoneRecord(
                uid=uid,
                zone_type="REJECTION_BEARISH",
                direction="BEARISH",
                zone_high=round(z_high, 4),
                zone_low=round(z_low, 4),
                origin_start_timestamp=bar.timestamp,
                origin_end_timestamp=bar.timestamp,
                detected_at=bar.candle_close_time,
                confirmed_at=bar.candle_close_time,
                available_at=bar.candle_close_time,
                invalidation_level=round(z_high, 4),
                status="ACTIVE",
                created_bar_index=bar_idx,
                max_age_bars=cfg.max_age_bars,
                evidence=[f"rejected {hit[0]}={hit[1]:.2f}", f"upper_wick_ratio={upper_wick/c_range:.2f}"],
            )
            zones.append(z)
            events.append(
                ZoneEventRecord(
                    zone_uid=uid,
                    event_type="CREATED",
                    event_timestamp=bar.timestamp,
                    available_at=bar.candle_close_time,
                    previous_status=None,
                    new_status="ACTIVE",
                    fill_percentage=0.0,
                    evidence=z.evidence,
                )
            )

    return zones, events
