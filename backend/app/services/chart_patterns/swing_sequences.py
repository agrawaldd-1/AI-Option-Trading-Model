from typing import Sequence

from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import IST, TIMEFRAME_SECONDS, CandleBar
from app.services.patterns.validation import is_valid_candle_bar


def get_available_swings(
    all_swings: Sequence[SwingPointRecord],
    as_of_ts,
    max_swings: int = 24,
) -> list[SwingPointRecord]:
    """Return confirmed swings strictly available at or before as_of_ts, chronologically ordered."""
    avail = [s for s in all_swings if s.available_at <= as_of_ts]
    return avail[-max_swings:]


def validate_swing_span(
    bars: Sequence[CandleBar],
    start_idx: int,
    end_idx: int,
    timeframe: str,
    min_bars: int,
    max_bars: int,
    session_policy: str = "allow_multi_session_with_age_cap",
) -> bool:
    """Validate span duration, candle quality, and session/interval integrity across [start_idx..end_idx]."""
    if start_idx < 0 or end_idx >= len(bars) or end_idx <= start_idx:
        return False
    span = end_idx - start_idx + 1
    if span < min_bars or span > max_bars:
        return False

    sub = bars[start_idx : end_idx + 1]
    if any(not is_valid_candle_bar(b, timeframe) for b in sub):
        return False

    if timeframe != "1d" and session_policy == "strict_same_session":
        d0 = sub[0].timestamp.astimezone(IST).date()
        if any(b.timestamp.astimezone(IST).date() != d0 for b in sub):
            return False
        exp_sec = TIMEFRAME_SECONDS.get(timeframe)
        if exp_sec:
            for p, c in zip(sub, sub[1:]):
                if (c.timestamp - p.timestamp).total_seconds() != exp_sec:
                    return False

    return True
