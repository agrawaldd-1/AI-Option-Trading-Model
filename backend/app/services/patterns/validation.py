import math
from typing import Sequence

from app.services.patterns.geometry import IST, TIMEFRAME_SECONDS, CandleBar

SUPPORTED_PATTERN_TIMEFRAMES = {"5m", "15m", "1h", "1d"}


def _is_tz_aware(dt: object) -> bool:
    return getattr(dt, "tzinfo", None) is not None and dt.utcoffset() is not None  # type: ignore[union-attr]


def _is_valid_duration(bar: CandleBar, timeframe: str) -> bool:
    if timeframe == "1d":
        return bar.candle_close_time >= bar.timestamp
    dur = (bar.candle_close_time - bar.timestamp).total_seconds()
    expected = TIMEFRAME_SECONDS.get(timeframe)
    if expected is None:
        return False
    if timeframe in ("5m", "15m"):
        return dur == expected
    if timeframe == "1h":
        if dur == expected:
            return True
        ts_ist = bar.timestamp.astimezone(IST)
        is_session_end_partial = bar.source_version == "agg_5m_to_1h_session_end" or (
            ts_ist.hour == 15 and ts_ist.minute == 15
        )
        return dur == 900 and is_session_end_partial
    return dur > 0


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
    if timeframe is not None and not _is_valid_duration(bar, timeframe):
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
        if not _is_valid_duration(bar, timeframe):
            raise ValueError(f"Invalid candle_close_time duration for timeframe {timeframe}.")
        if i > 0 and bars[i].timestamp <= bars[i - 1].timestamp:
            raise ValueError("Input candles must be strictly increasing chronologically.")
