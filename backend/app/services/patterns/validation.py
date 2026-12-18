from typing import Sequence

from app.services.patterns.geometry import CandleBar

SUPPORTED_PATTERN_TIMEFRAMES = {"5m", "15m", "1h", "1d"}


def is_valid_candle_bar(bar: CandleBar) -> bool:
    """Reject invalid OHLC relationships or non-positive prices."""
    if bar.open <= 0 or bar.high <= 0 or bar.low <= 0 or bar.close <= 0:
        return False
    if bar.high < bar.low:
        return False
    if bar.high < bar.open or bar.high < bar.close:
        return False
    if bar.low > bar.open or bar.low > bar.close:
        return False
    if bar.quality_status != "VALID":
        return False
    return True


def validate_pattern_inputs(bars: Sequence[CandleBar], timeframe: str) -> None:
    if timeframe not in SUPPORTED_PATTERN_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe for candlestick patterns: {timeframe}")
    for i in range(1, len(bars)):
        if bars[i].timestamp <= bars[i - 1].timestamp:
            raise ValueError("Input candles must be strictly increasing chronologically.")
