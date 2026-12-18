import math
from typing import Sequence

from app.services.patterns.geometry import TIMEFRAME_SECONDS, CandleBar

SUPPORTED_PATTERN_TIMEFRAMES = {"5m", "15m", "1h", "1d"}


def _is_tz_aware(dt: object) -> bool:
    return getattr(dt, "tzinfo", None) is not None and dt.utcoffset() is not None  # type: ignore[union-attr]


def is_valid_candle_bar(bar: CandleBar, timeframe: str | None = None) -> bool:
    """Reject NaN/inf, non-positive/invalid OHLC, naive timestamps, invalid close times, or non-VALID bars."""
    prices = (bar.open, bar.high, bar.low, bar.close)
    if any(not isinstance(p, (int, float)) or not math.isfinite(p) or p <= 0 for p in prices):
        return False
    if not isinstance(bar.volume, (int, float)) or not math.isfinite(bar.volume) or bar.volume < 0:
        return False
    if bar.high < bar.low:
        return False
    if bar.high < bar.open or bar.high < bar.close:
        return False
    if bar.low > bar.open or bar.low > bar.close:
        return False
    if not _is_tz_aware(bar.timestamp) or not _is_tz_aware(bar.candle_close_time):
        return False
    if bar.candle_close_time < bar.timestamp:
        return False
    if timeframe is not None and timeframe != "1d":
        if bar.candle_close_time <= bar.timestamp:
            return False
        max_sec = TIMEFRAME_SECONDS.get(timeframe)
        if max_sec is not None and (bar.candle_close_time - bar.timestamp).total_seconds() > max_sec:
            return False
    if bar.quality_status != "VALID":
        return False
    return True


def validate_pattern_inputs(bars: Sequence[CandleBar], timeframe: str) -> None:
    if timeframe not in SUPPORTED_PATTERN_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe for candlestick patterns: {timeframe}")
    for i, bar in enumerate(bars):
        if not _is_tz_aware(bar.timestamp) or not _is_tz_aware(bar.candle_close_time):
            raise ValueError("All candle timestamps and candle_close_time values must be timezone-aware.")
        if bar.candle_close_time < bar.timestamp or (timeframe != "1d" and bar.candle_close_time <= bar.timestamp):
            raise ValueError("Invalid candle_close_time relative to candle timestamp.")
        if i > 0 and bars[i].timestamp <= bars[i - 1].timestamp:
            raise ValueError("Input candles must be strictly increasing chronologically.")
