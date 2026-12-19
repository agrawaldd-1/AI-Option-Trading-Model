import math
from typing import Sequence

from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar, validate_pattern_inputs

CHART_SUPPORTED_TIMEFRAMES = {"5m", "15m", "1h", "1d"}


def validate_chart_inputs(bars: Sequence[CandleBar], timeframe: str) -> None:
    if timeframe not in CHART_SUPPORTED_TIMEFRAMES:
        raise ValueError(f"Unsupported chart pattern timeframe: {timeframe}")
    validate_pattern_inputs(bars, timeframe)


def valid_atr(atr: float | None) -> float | None:
    if atr is None or not isinstance(atr, (int, float)) or not math.isfinite(float(atr)) or float(atr) <= 0.0:
        return None
    return float(atr)


def valid_candle_slice(bars: Sequence[CandleBar], timeframe: str) -> bool:
    return bool(bars) and all(is_valid_candle_bar(b, timeframe) for b in bars)
