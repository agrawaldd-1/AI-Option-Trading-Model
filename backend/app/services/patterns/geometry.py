from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Sequence
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

TIMEFRAME_SECONDS = {
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "1d": 86400,
}


@dataclass(frozen=True)
class CandleBar:
    timestamp: datetime
    candle_close_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    quality_status: str = "VALID"
    source_version: str = "v1"


@dataclass(frozen=True)
class CandleGeometry:
    candle_range: float
    real_body: float
    upper_wick: float
    lower_wick: float
    body_ratio: float
    upper_wick_ratio: float
    lower_wick_ratio: float
    close_location: float
    direction: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    relative_body_size: float | None
    relative_range: float | None


def compute_candle_geometry(
    bar: CandleBar,
    trailing_bars: Sequence[CandleBar] | None = None,
) -> CandleGeometry:
    """Compute deterministic candle geometry; safely handles zero-range candles."""
    c_range = bar.high - bar.low
    real_body = abs(bar.close - bar.open)
    upper_wick = bar.high - max(bar.open, bar.close)
    lower_wick = min(bar.open, bar.close) - bar.low

    if c_range <= 0.0:
        body_ratio = 0.0
        upper_ratio = 0.0
        lower_ratio = 0.0
        close_loc = 0.5
    else:
        body_ratio = real_body / c_range
        upper_ratio = upper_wick / c_range
        lower_ratio = lower_wick / c_range
        close_loc = (bar.close - bar.low) / c_range

    if bar.close > bar.open:
        direction: Literal["BULLISH", "BEARISH", "NEUTRAL"] = "BULLISH"
    elif bar.close < bar.open:
        direction = "BEARISH"
    else:
        direction = "NEUTRAL"

    rel_body: float | None = None
    rel_range: float | None = None
    if trailing_bars:
        avg_body = sum(abs(b.close - b.open) for b in trailing_bars) / len(trailing_bars)
        avg_range = sum((b.high - b.low) for b in trailing_bars) / len(trailing_bars)
        if avg_body > 0.0:
            rel_body = real_body / avg_body
        if avg_range > 0.0:
            rel_range = c_range / avg_range

    return CandleGeometry(
        candle_range=c_range,
        real_body=real_body,
        upper_wick=upper_wick,
        lower_wick=lower_wick,
        body_ratio=body_ratio,
        upper_wick_ratio=upper_ratio,
        lower_wick_ratio=lower_ratio,
        close_location=close_loc,
        direction=direction,
        relative_body_size=rel_body,
        relative_range=rel_range,
    )


def are_consecutive_bars(
    bars: Sequence[CandleBar],
    timeframe: str,
    session_policy: str = "strict_same_session",
) -> bool:
    """Verify multi-candle pattern bars are strictly chronological, consecutive, and within session policy."""
    if len(bars) <= 1:
        return True
    expected_sec = TIMEFRAME_SECONDS.get(timeframe)
    if expected_sec is None:
        return False

    for prev, curr in zip(bars, bars[1:]):
        if curr.timestamp <= prev.timestamp:
            return False
        if timeframe == "1d":
            # Daily consecutive trading days may span weekends/holidays
            continue
        diff_sec = (curr.timestamp - prev.timestamp).total_seconds()
        if diff_sec != expected_sec:
            return False
        if session_policy == "strict_same_session":
            if prev.timestamp.astimezone(IST).date() != curr.timestamp.astimezone(IST).date():
                return False
    return True


def check_prior_trend(
    trailing_bars: Sequence[CandleBar],
    expected: Literal["DOWNTREND", "UPTREND"],
    lookback: int = 5,
) -> bool:
    """Causal prior-trend check over trailing completed bars strictly before pattern start."""
    if len(trailing_bars) < lookback:
        return False
    window = trailing_bars[-lookback:]
    net_move = window[-1].close - window[0].open
    if expected == "DOWNTREND":
        return net_move < 0.0
    return net_move > 0.0
