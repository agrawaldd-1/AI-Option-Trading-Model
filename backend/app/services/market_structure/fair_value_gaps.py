from typing import Sequence

from app.services.market_structure.base import MarketZoneRecord, ZoneEventRecord
from app.services.market_structure.configuration import FairValueGapConfig
from app.services.patterns.geometry import CandleBar, are_consecutive_bars


def detect_fvg_at_bar(
    bars: Sequence[CandleBar],
    bar_idx: int,
    timeframe: str,
    atr: float | None,
    cfg: FairValueGapConfig,
) -> tuple[list[MarketZoneRecord], list[ZoneEventRecord]]:
    """
    Detect 3-candle Fair Value Gaps (FVG) only after candle 3 closes.
    Bullish FVG: c3.low > c1.high; Bearish FVG: c3.high < c1.low.
    """
    if bar_idx < 2:
        return [], []

    c1, c2, c3 = bars[bar_idx - 2], bars[bar_idx - 1], bars[bar_idx]
    if cfg.require_consecutive_candles and not are_consecutive_bars((c1, c2, c3), timeframe, "strict_same_session"):
        return [], []

    min_gap = (atr * cfg.min_gap_atr) if (atr and atr > 0) else 0.0
    zones: list[MarketZoneRecord] = []
    events: list[ZoneEventRecord] = []

    if c3.low > c1.high:
        gap_pts = c3.low - c1.high
        if gap_pts >= min_gap and gap_pts > 0:
            gap_atr = (gap_pts / atr) if (atr and atr > 0) else None
            uid = f"BULLISH_FVG:{timeframe}:{c1.timestamp.isoformat()}:{c3.timestamp.isoformat()}"
            z = MarketZoneRecord(
                uid=uid,
                zone_type="BULLISH_FVG",
                direction="BULLISH",
                zone_high=round(c3.low, 4),
                zone_low=round(c1.high, 4),
                origin_start_timestamp=c1.timestamp,
                origin_end_timestamp=c3.timestamp,
                detected_at=c3.candle_close_time,
                confirmed_at=c3.candle_close_time,
                available_at=c3.candle_close_time,
                invalidation_level=round(c1.high, 4),
                status="ACTIVE",
                gap_points=round(gap_pts, 4),
                gap_atr=round(gap_atr, 4) if gap_atr is not None else None,
                fill_percentage=0.0,
                unfilled_high=round(c3.low, 4),
                unfilled_low=round(c1.high, 4),
                created_bar_index=bar_idx,
                max_age_bars=cfg.max_age_bars,
                evidence=[f"c3.low={c3.low:.2f} > c1.high={c1.high:.2f}", f"gap_pts={gap_pts:.2f}"],
            )
            zones.append(z)
            events.append(
                ZoneEventRecord(
                    zone_uid=uid,
                    event_type="CREATED",
                    event_timestamp=c3.timestamp,
                    available_at=c3.candle_close_time,
                    previous_status=None,
                    new_status="ACTIVE",
                    fill_percentage=0.0,
                    evidence=z.evidence,
                )
            )
    elif c3.high < c1.low:
        gap_pts = c1.low - c3.high
        if gap_pts >= min_gap and gap_pts > 0:
            gap_atr = (gap_pts / atr) if (atr and atr > 0) else None
            uid = f"BEARISH_FVG:{timeframe}:{c1.timestamp.isoformat()}:{c3.timestamp.isoformat()}"
            z = MarketZoneRecord(
                uid=uid,
                zone_type="BEARISH_FVG",
                direction="BEARISH",
                zone_high=round(c1.low, 4),
                zone_low=round(c3.high, 4),
                origin_start_timestamp=c1.timestamp,
                origin_end_timestamp=c3.timestamp,
                detected_at=c3.candle_close_time,
                confirmed_at=c3.candle_close_time,
                available_at=c3.candle_close_time,
                invalidation_level=round(c1.low, 4),
                status="ACTIVE",
                gap_points=round(gap_pts, 4),
                gap_atr=round(gap_atr, 4) if gap_atr is not None else None,
                fill_percentage=0.0,
                unfilled_high=round(c1.low, 4),
                unfilled_low=round(c3.high, 4),
                created_bar_index=bar_idx,
                max_age_bars=cfg.max_age_bars,
                evidence=[f"c3.high={c3.high:.2f} < c1.low={c1.low:.2f}", f"gap_pts={gap_pts:.2f}"],
            )
            zones.append(z)
            events.append(
                ZoneEventRecord(
                    zone_uid=uid,
                    event_type="CREATED",
                    event_timestamp=c3.timestamp,
                    available_at=c3.candle_close_time,
                    previous_status=None,
                    new_status="ACTIVE",
                    fill_percentage=0.0,
                    evidence=z.evidence,
                )
            )

    return zones, events
