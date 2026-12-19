from typing import Sequence

from app.services.market_structure.base import SwingPointRecord
from app.services.market_structure.configuration import SwingsConfig
from app.services.patterns.geometry import IST, TIMEFRAME_SECONDS, CandleBar
from app.services.patterns.validation import is_valid_candle_bar


def detect_causal_swing_at_bar(
    bars: Sequence[CandleBar],
    bar_idx: int,
    timeframe: str,
    cfg: SwingsConfig,
    atr_at_pivot: float | None,
    last_sh: SwingPointRecord | None,
    last_sl: SwingPointRecord | None,
) -> list[SwingPointRecord]:
    """
    Causal swing detection at bar_idx: pivot at (bar_idx - cfg.right_bars) is confirmed
    ONLY after bar_idx closes. Enforces exact candle intervals and quality across the window.
    """
    needed = cfg.left_bars + cfg.right_bars + 1
    if bar_idx + 1 < needed:
        return []

    pivot_idx = bar_idx - cfg.right_bars
    win_start = pivot_idx - cfg.left_bars
    win_end = bar_idx + 1
    window = bars[win_start:win_end]
    pivot_bar = bars[pivot_idx]
    confirm_bar = bars[bar_idx]

    if any(not is_valid_candle_bar(b, timeframe) for b in window):
        return []

    if timeframe != "1d":
        expected_sec = TIMEFRAME_SECONDS.get(timeframe)
        if expected_sec is None:
            return []
        for prev_b, curr_b in zip(window, window[1:]):
            if (curr_b.timestamp - prev_b.timestamp).total_seconds() != expected_sec:
                return []
            if (
                cfg.session_boundary_policy == "strict_same_session"
                and prev_b.timestamp.astimezone(IST).date() != curr_b.timestamp.astimezone(IST).date()
            ):
                return []

    out: list[SwingPointRecord] = []
    highs = [b.high for b in window]
    lows = [b.low for b in window]
    local_pivot_pos = cfg.left_bars

    # Swing High check with tie policy
    max_h = max(highs)
    is_sh = False
    if pivot_bar.high == max_h:
        if cfg.tie_policy == "strict_first":
            is_sh = highs.index(max_h) == local_pivot_pos
        else:
            last_pos = len(highs) - 1 - highs[::-1].index(max_h)
            is_sh = last_pos == local_pivot_pos

    if is_sh and (last_sh is None or (pivot_idx - last_sh.pivot_bar_index) >= cfg.min_separation_bars):
        min_surround_low = min(lows)
        prom_atr = ((pivot_bar.high - min_surround_low) / atr_at_pivot) if (atr_at_pivot and atr_at_pivot > 0) else None
        if prom_atr is None or prom_atr >= cfg.min_prominence_atr:
            out.append(
                SwingPointRecord(
                    uid=f"SH:{timeframe}:{pivot_bar.timestamp.isoformat()}",
                    swing_type="SWING_HIGH",
                    price=pivot_bar.high,
                    pivot_timestamp=pivot_bar.timestamp,
                    pivot_bar_index=pivot_idx,
                    confirmation_timestamp=confirm_bar.candle_close_time,
                    available_at=confirm_bar.candle_close_time,
                    prominence_atr=round(prom_atr, 4) if prom_atr is not None else None,
                    evidence=[
                        f"pivot_ts={pivot_bar.timestamp.isoformat()}",
                        f"confirmed_at={confirm_bar.candle_close_time.isoformat()}",
                        f"left={cfg.left_bars},right={cfg.right_bars}",
                    ],
                )
            )

    # Swing Low check with tie policy
    min_l = min(lows)
    is_sl = False
    if pivot_bar.low == min_l:
        if cfg.tie_policy == "strict_first":
            is_sl = lows.index(min_l) == local_pivot_pos
        else:
            last_pos = len(lows) - 1 - lows[::-1].index(min_l)
            is_sl = last_pos == local_pivot_pos

    if is_sl and (last_sl is None or (pivot_idx - last_sl.pivot_bar_index) >= cfg.min_separation_bars):
        max_surround_high = max(highs)
        prom_atr = ((max_surround_high - pivot_bar.low) / atr_at_pivot) if (atr_at_pivot and atr_at_pivot > 0) else None
        if prom_atr is None or prom_atr >= cfg.min_prominence_atr:
            out.append(
                SwingPointRecord(
                    uid=f"SL:{timeframe}:{pivot_bar.timestamp.isoformat()}",
                    swing_type="SWING_LOW",
                    price=pivot_bar.low,
                    pivot_timestamp=pivot_bar.timestamp,
                    pivot_bar_index=pivot_idx,
                    confirmation_timestamp=confirm_bar.candle_close_time,
                    available_at=confirm_bar.candle_close_time,
                    prominence_atr=round(prom_atr, 4) if prom_atr is not None else None,
                    evidence=[
                        f"pivot_ts={pivot_bar.timestamp.isoformat()}",
                        f"confirmed_at={confirm_bar.candle_close_time.isoformat()}",
                        f"left={cfg.left_bars},right={cfg.right_bars}",
                    ],
                )
            )

    return out
