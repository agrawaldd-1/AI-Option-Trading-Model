from typing import Sequence

from app.services.market_structure.base import MarketZoneRecord, ZoneEventRecord
from app.services.market_structure.configuration import SupplyDemandConfig
from app.services.patterns.geometry import CandleBar


def detect_supply_demand_at_bar(
    bars: Sequence[CandleBar],
    bar_idx: int,
    timeframe: str,
    atr: float | None,
    cfg: SupplyDemandConfig,
) -> tuple[list[MarketZoneRecord], list[ZoneEventRecord]]:
    """
    Detect Demand and Supply zones ONLY when a displacement candle completes after a compact base.
    Never exposes a zone before the displacement candle closes.
    """
    if bar_idx < 2 or atr is None or atr <= 0:
        return [], []

    disp = bars[bar_idx]
    disp_body = abs(disp.close - disp.open)
    disp_atr = disp_body / atr
    if disp_atr < cfg.min_displacement_atr:
        return [], []

    # Look back up to max_base_candles immediately before displacement
    base_bars: list[CandleBar] = []
    for k in range(bar_idx - 1, max(-1, bar_idx - 1 - cfg.max_base_candles), -1):
        b = bars[k]
        b_range = b.high - b.low
        b_body = abs(b.close - b.open)
        body_ratio = (b_body / b_range) if b_range > 0 else 0.0
        if body_ratio <= cfg.max_base_body_ratio and (b_range / atr) <= 1.2:
            base_bars.append(b)
        else:
            break

    if not base_bars:
        return [], []
    base_bars.reverse()

    is_bullish_disp = disp.close > disp.open
    zone_type = "DEMAND" if is_bullish_disp else "SUPPLY"
    direction = "BULLISH" if is_bullish_disp else "BEARISH"

    if cfg.zone_convention == "full_range":
        z_high = max(b.high for b in base_bars)
        z_low = min(b.low for b in base_bars)
    elif cfg.zone_convention == "body_only":
        z_high = max(max(b.open, b.close) for b in base_bars)
        z_low = min(min(b.open, b.close) for b in base_bars)
    else:  # body_to_wick
        if is_bullish_disp:
            z_high = max(max(b.open, b.close) for b in base_bars)
            z_low = min(b.low for b in base_bars)
        else:
            z_high = max(b.high for b in base_bars)
            z_low = min(min(b.open, b.close) for b in base_bars)

    inv_level = z_low if is_bullish_disp else z_high
    uid = f"{zone_type}:{timeframe}:{base_bars[0].timestamp.isoformat()}:{disp.timestamp.isoformat()}"
    zone = MarketZoneRecord(
        uid=uid,
        zone_type=zone_type,  # type: ignore[arg-type]
        direction=direction,  # type: ignore[arg-type]
        zone_high=round(z_high, 4),
        zone_low=round(z_low, 4),
        origin_start_timestamp=base_bars[0].timestamp,
        origin_end_timestamp=base_bars[-1].timestamp,
        detected_at=disp.candle_close_time,
        confirmed_at=disp.candle_close_time,
        available_at=disp.candle_close_time,
        invalidation_level=round(inv_level, 4),
        status="ACTIVE",
        displacement_atr=round(disp_atr, 4),
        created_bar_index=bar_idx,
        max_age_bars=cfg.max_age_bars,
        evidence=[
            f"base_candles={len(base_bars)}",
            f"displacement_atr={disp_atr:.2f} >= {cfg.min_displacement_atr}",
            f"convention={cfg.zone_convention}",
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
