from typing import Sequence

from app.services.market_structure.base import MarketZoneRecord, StructureEventRecord, ZoneEventRecord
from app.services.market_structure.configuration import OrderBlockConfig
from app.services.patterns.geometry import CandleBar


def detect_order_blocks_at_bar(
    bars: Sequence[CandleBar],
    bar_idx: int,
    timeframe: str,
    atr: float | None,
    break_events: Sequence[StructureEventRecord],
    cfg: OrderBlockConfig,
) -> tuple[list[MarketZoneRecord], list[ZoneEventRecord]]:
    """
    Objective research Order Block definition:
    Last opposing candle preceding a confirmed displacement (and optional BOS/CHoCH).
    Available only when the required structural confirmation completes.
    """
    if bar_idx < 2 or atr is None or atr <= 0:
        return [], []

    disp = bars[bar_idx]
    disp_atr = abs(disp.close - disp.open) / atr
    if disp_atr < cfg.min_displacement_atr:
        return [], []

    is_bull = disp.close > disp.open
    matching_break = next(
        (
            ev
            for ev in break_events
            if ev.event_type in ("BOS", "CHOCH") and ev.direction == ("BULLISH" if is_bull else "BEARISH")
        ),
        None,
    )
    if cfg.require_bos and matching_break is None:
        return [], []

    origin_bar: CandleBar | None = None
    for k in range(bar_idx - 1, max(-1, bar_idx - 1 - cfg.max_origin_lookback), -1):
        b = bars[k]
        if is_bull and b.close < b.open:
            origin_bar = b
            break
        if (not is_bull) and b.close > b.open:
            origin_bar = b
            break

    if origin_bar is None:
        return [], []

    if cfg.zone_convention == "body_only":
        z_high = max(origin_bar.open, origin_bar.close)
        z_low = min(origin_bar.open, origin_bar.close)
    else:
        z_high = origin_bar.high
        z_low = origin_bar.low

    z_type = "BULLISH_OB" if is_bull else "BEARISH_OB"
    direction = "BULLISH" if is_bull else "BEARISH"
    inv_level = z_low if is_bull else z_high
    uid = f"{z_type}:{timeframe}:{origin_bar.timestamp.isoformat()}:{disp.timestamp.isoformat()}"

    zone = MarketZoneRecord(
        uid=uid,
        zone_type=z_type,  # type: ignore[arg-type]
        direction=direction,  # type: ignore[arg-type]
        zone_high=round(z_high, 4),
        zone_low=round(z_low, 4),
        origin_start_timestamp=origin_bar.timestamp,
        origin_end_timestamp=origin_bar.timestamp,
        detected_at=disp.candle_close_time,
        confirmed_at=disp.candle_close_time,
        available_at=disp.candle_close_time,
        invalidation_level=round(inv_level, 4),
        status="ACTIVE",
        displacement_atr=round(disp_atr, 4),
        created_bar_index=bar_idx,
        max_age_bars=cfg.max_age_bars,
        related_event_uid=matching_break.uid if matching_break else None,
        evidence=[
            f"origin_candle={origin_bar.timestamp.isoformat()}",
            f"displacement_atr={disp_atr:.2f}",
            f"bos_linked={matching_break.uid if matching_break else 'none'}",
        ],
    )
    ev = ZoneEventRecord(
        zone_uid=uid,
        event_type="CREATED",
        event_timestamp=disp.timestamp,
        available_at=disp.candle_close_time,
        previous_status=None,
        new_status="ACTIVE",
        fill_percentage=0.0,
        evidence=zone.evidence,
    )
    return [zone], [ev]
