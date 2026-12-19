from datetime import datetime
from typing import Sequence

from app.services.market_structure.base import StructureEventRecord, StructureState
from app.services.market_structure.configuration import LiquiditySweepConfig
from app.services.patterns.geometry import CandleBar


def detect_liquidity_sweeps(
    bars: Sequence[CandleBar],
    bar_idx: int,
    timeframe: str,
    prior_state: StructureState,
    high_levels: list[tuple[str, float, datetime]],
    low_levels: list[tuple[str, float, datetime]],
    atr: float | None,
    cfg: LiquiditySweepConfig,
) -> list[StructureEventRecord]:
    """
    Detect high-side and low-side price sweeps against previously available reference levels
    (confirmed swings, EQH/EQL clusters, PDH/PDL, PWH/PWL, ORH/ORL).
    Distinguishes single-candle sweeps from multi-candle failed breakouts.
    """
    bar = bars[bar_idx]
    min_breach = (atr * cfg.min_breach_atr) if (atr and atr > 0) else 0.0
    events: list[StructureEventRecord] = []
    seen_labels: set[str] = set()

    # High-side sweeps: high breaches level, close returns below level
    for lvl_name, lvl_val, lvl_avail in high_levels:
        if lvl_avail >= bar.candle_close_time or lvl_name in seen_labels:
            continue
        breach = bar.high - lvl_val
        if breach > min_breach and (not cfg.require_close_back_inside or bar.close < lvl_val):
            seen_labels.add(lvl_name)
            c_range = max(bar.high - bar.low, 1e-6)
            rej_strength = round((bar.high - bar.close) / c_range, 4)
            events.append(
                StructureEventRecord(
                    uid=f"SWEEP:HIGH:{lvl_name}:{timeframe}:{bar.timestamp.isoformat()}",
                    event_type="LIQUIDITY_SWEEP",
                    direction="BEARISH",
                    origin_timestamp=bar.timestamp,
                    detected_at=bar.candle_close_time,
                    confirmed_at=bar.candle_close_time,
                    available_at=bar.candle_close_time,
                    reference_level=lvl_val,
                    break_price=bar.high,
                    reference_swing_uid=lvl_name,
                    prior_structure=prior_state,
                    resulting_structure=prior_state,
                    breach_depth=round(breach, 4),
                    rejection_strength=rej_strength,
                    sweep_kind="SINGLE_CANDLE",
                    evidence=[
                        f"high_side_sweep {lvl_name}={lvl_val:.2f}",
                        f"breach={breach:.2f}, close={bar.close:.2f}, rej_strength={rej_strength:.2f}",
                    ],
                )
            )
        elif bar_idx >= cfg.multi_candle_window:
            # Multi-candle failed breakout: prior candle closed above level, current closes back below
            prev_bars = bars[bar_idx - cfg.multi_candle_window + 1 : bar_idx]
            if any(pb.close > lvl_val + min_breach for pb in prev_bars) and bar.close < lvl_val:
                seen_labels.add(lvl_name)
                max_hi = max(pb.high for pb in (*prev_bars, bar))
                events.append(
                    StructureEventRecord(
                        uid=f"SWEEP:MULTI_HIGH:{lvl_name}:{timeframe}:{bar.timestamp.isoformat()}",
                        event_type="LIQUIDITY_SWEEP",
                        direction="BEARISH",
                        origin_timestamp=prev_bars[0].timestamp,
                        detected_at=bar.candle_close_time,
                        confirmed_at=bar.candle_close_time,
                        available_at=bar.candle_close_time,
                        reference_level=lvl_val,
                        break_price=max_hi,
                        reference_swing_uid=lvl_name,
                        prior_structure=prior_state,
                        resulting_structure=prior_state,
                        breach_depth=round(max_hi - lvl_val, 4),
                        rejection_strength=round((max_hi - bar.close) / max(max_hi - bar.low, 1e-6), 4),
                        sweep_kind="MULTI_CANDLE_FAILED_BREAKOUT",
                        evidence=[f"multi_candle_failed_breakout above {lvl_name}={lvl_val:.2f}"],
                    )
                )

    # Low-side sweeps: low breaches level, close returns above level
    for lvl_name, lvl_val, lvl_avail in low_levels:
        if lvl_avail >= bar.candle_close_time or lvl_name in seen_labels:
            continue
        breach = lvl_val - bar.low
        if breach > min_breach and (not cfg.require_close_back_inside or bar.close > lvl_val):
            seen_labels.add(lvl_name)
            c_range = max(bar.high - bar.low, 1e-6)
            rej_strength = round((bar.close - bar.low) / c_range, 4)
            events.append(
                StructureEventRecord(
                    uid=f"SWEEP:LOW:{lvl_name}:{timeframe}:{bar.timestamp.isoformat()}",
                    event_type="LIQUIDITY_SWEEP",
                    direction="BULLISH",
                    origin_timestamp=bar.timestamp,
                    detected_at=bar.candle_close_time,
                    confirmed_at=bar.candle_close_time,
                    available_at=bar.candle_close_time,
                    reference_level=lvl_val,
                    break_price=bar.low,
                    reference_swing_uid=lvl_name,
                    prior_structure=prior_state,
                    resulting_structure=prior_state,
                    breach_depth=round(breach, 4),
                    rejection_strength=rej_strength,
                    sweep_kind="SINGLE_CANDLE",
                    evidence=[
                        f"low_side_sweep {lvl_name}={lvl_val:.2f}",
                        f"breach={breach:.2f}, close={bar.close:.2f}, rej_strength={rej_strength:.2f}",
                    ],
                )
            )
        elif bar_idx >= cfg.multi_candle_window:
            prev_bars = bars[bar_idx - cfg.multi_candle_window + 1 : bar_idx]
            if any(pb.close < lvl_val - min_breach for pb in prev_bars) and bar.close > lvl_val:
                seen_labels.add(lvl_name)
                min_lo = min(pb.low for pb in (*prev_bars, bar))
                events.append(
                    StructureEventRecord(
                        uid=f"SWEEP:MULTI_LOW:{lvl_name}:{timeframe}:{bar.timestamp.isoformat()}",
                        event_type="LIQUIDITY_SWEEP",
                        direction="BULLISH",
                        origin_timestamp=prev_bars[0].timestamp,
                        detected_at=bar.candle_close_time,
                        confirmed_at=bar.candle_close_time,
                        available_at=bar.candle_close_time,
                        reference_level=lvl_val,
                        break_price=min_lo,
                        reference_swing_uid=lvl_name,
                        prior_structure=prior_state,
                        resulting_structure=prior_state,
                        breach_depth=round(lvl_val - min_lo, 4),
                        rejection_strength=round((bar.close - min_lo) / max(bar.high - min_lo, 1e-6), 4),
                        sweep_kind="MULTI_CANDLE_FAILED_BREAKOUT",
                        evidence=[f"multi_candle_failed_breakdown below {lvl_name}={lvl_val:.2f}"],
                    )
                )

    return events
