from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Literal

SetupStatus = Literal["PENDING_CONFIRMATION", "CONFIRMED", "INVALIDATED", "EXPIRED", "UNAVAILABLE"]
SetupDirection = Literal["BULLISH", "BEARISH", "NEUTRAL"]


@dataclass(frozen=True)
class SetupDefinition:
    setup_name: str
    setup_group: str  # OPENING_RANGE_BREAKOUT, VWAP, GAP, TREND_PIVOT
    directional_hypothesis: str
    required_regime: str
    required_data: tuple[str, ...]
    version: str
    description: str


@dataclass
class SetupDetectionResult:
    instrument: str
    setup_name: str
    setup_version: str
    timeframe: str
    direction: SetupDirection
    detected_at: datetime
    available_at: datetime
    status: SetupStatus
    reference_level: float | None
    invalidation_level: float | None
    confirmation_level: float | None = None
    confirmed_at: datetime | None = None
    invalidated_at: datetime | None = None
    expired_at: datetime | None = None
    higher_timeframe_context: str = "UNCERTAIN"
    related_pattern_ids: list[int] = field(default_factory=list)
    related_structure_event_ids: list[int] = field(default_factory=list)
    related_zone_ids: list[int] = field(default_factory=list)
    feature_version: str = "1.0.1"
    configuration_hash: str = ""
    dataset_version: str = "v1"
    confidence_probability: float | None = None  # Always null in Phase 6
    data_quality: str = "VALID"
    evidence: list[str] = field(default_factory=list)
    unavailable_reasons: list[str] = field(default_factory=list)
    confirmation_window: int = 3
    origin_timestamp: datetime | None = None


@dataclass
class SetupLifecycleEventRecord:
    setup_key: tuple[str, datetime]  # (setup_name, detected_at)
    event_type: str  # DETECTED, CONFIRMED, INVALIDATED, EXPIRED, UNAVAILABLE
    event_timestamp: datetime
    available_at: datetime
    previous_status: str | None
    new_status: SetupStatus
    evidence: list[str] = field(default_factory=list)


SetupDetectorFunc = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None]
