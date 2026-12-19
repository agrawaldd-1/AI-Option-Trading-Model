from datetime import time, timedelta
from typing import Sequence

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import IST, TIMEFRAME_SECONDS, CandleBar
from app.services.patterns.validation import is_valid_candle_bar

_SESSION_OPEN_IST = time(9, 15)
_SESSION_LAST_BAR_START_IST: dict[str, time] = {
    "5m": time(15, 25),
    "15m": time(15, 15),
    "1h": time(15, 15),
}


def _has_skipped_trading_day(prev_date, curr_date) -> bool:
    """Return True if any NSE trading day was skipped strictly between prev_date and curr_date."""
    d = prev_date + timedelta(days=1)
    while d < curr_date:
        if is_nse_trading_day(d):
            return True
        d += timedelta(days=1)
    return False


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
    """Validate span duration, candle quality, and calendar-aware session/interval continuity across [start_idx..end_idx]."""
    if start_idx < 0 or end_idx >= len(bars) or end_idx <= start_idx:
        return False
    span = end_idx - start_idx + 1
    if span < min_bars or span > max_bars:
        return False

    sub = bars[start_idx : end_idx + 1]
    if any(not is_valid_candle_bar(b, timeframe) for b in sub):
        return False

    if timeframe == "1d":
        for p, c in zip(sub, sub[1:]):
            p_date = p.timestamp.astimezone(IST).date()
            c_date = c.timestamp.astimezone(IST).date()
            if c_date <= p_date or _has_skipped_trading_day(p_date, c_date):
                return False
        return True

    exp_sec = TIMEFRAME_SECONDS.get(timeframe)
    last_bar_start = _SESSION_LAST_BAR_START_IST.get(timeframe)
    if not exp_sec:
        return False

    for p, c in zip(sub, sub[1:]):
        p_ist = p.timestamp.astimezone(IST)
        c_ist = c.timestamp.astimezone(IST)
        p_date = p_ist.date()
        c_date = c_ist.date()

        if p_date == c_date:
            if (c.timestamp - p.timestamp).total_seconds() != exp_sec:
                return False
        else:
            if session_policy == "strict_same_session":
                return False
            if c_date < p_date:
                return False
            if last_bar_start is not None and p_ist.time() != last_bar_start:
                return False
            if c_ist.time() != _SESSION_OPEN_IST:
                return False
            if _has_skipped_trading_day(p_date, c_date):
                return False

    return True
