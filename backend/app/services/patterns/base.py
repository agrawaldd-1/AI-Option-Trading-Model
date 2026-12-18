from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Literal

PatternDirection = Literal["BULLISH", "BEARISH", "NEUTRAL"]
ConfirmationStatus = Literal["PENDING_CONFIRMATION", "CONFIRMED", "INVALIDATED", "EXPIRED"]
ContextStatus = Literal["SUPPORTIVE", "CONFLICTING", "NEUTRAL", "UNAVAILABLE"]


@dataclass(frozen=True)
class PatternDefinition:
    pattern_name: str
    pattern_family: str  # candlestick_bullish, candlestick_bearish, candlestick_neutral
    direction: PatternDirection
    required_candles: int
    version: str
    description: str


@dataclass
class PatternDetectionResult:
    instrument: str
    pattern_name: str
    pattern_version: str
    feature_version: str
    timeframe: str
    direction: PatternDirection
    pattern_start_timestamp: datetime
    pattern_end_timestamp: datetime
    detected_at: datetime
    available_at: datetime
    pattern_high: float
    pattern_low: float
    confirmation_level: float
    invalidation_level: float
    confirmation_status: ConfirmationStatus = "PENDING_CONFIRMATION"
    breakout_direction: Literal["BULLISH", "BEARISH"] | None = None
    confirmed_at: datetime | None = None
    invalidated_at: datetime | None = None
    context_status: ContextStatus = "UNAVAILABLE"
    geometry_score: float | None = None
    confidence_probability: float | None = None  # Always null until calibrated in later phases
    data_quality: str = "VALID"
    evidence: list[str] = field(default_factory=list)
    confirmation_window: int = 3
    config_hash: str = ""


DetectorFunc = Callable[[Any, dict[str, Any]], tuple[bool, float | None, list[str]] | None]
