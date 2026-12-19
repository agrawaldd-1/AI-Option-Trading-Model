from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Literal

ChartPatternCategory = Literal["REVERSAL", "CONTINUATION", "ADVANCED"]
ChartPatternDirection = Literal["BULLISH", "BEARISH", "NEUTRAL"]
ChartPatternStatus = Literal[
    "FORMING",
    "PENDING_CONFIRMATION",
    "CONFIRMED",
    "INVALIDATED",
    "EXPIRED",
    "UNAVAILABLE",
]


@dataclass(frozen=True)
class ChartPatternDefinition:
    pattern_type: str
    category: ChartPatternCategory
    direction_hypothesis: ChartPatternDirection
    required_swings: int
    version: str
    description: str


@dataclass(frozen=True)
class ChartAnchorRecord:
    role: str  # LEFT_PEAK, TROUGH, RIGHT_PEAK, LEFT_SHOULDER, HEAD, RIGHT_SHOULDER, UPPER_TOUCH, LOWER_TOUCH, RIM_LEFT, RIM_RIGHT
    swing_id: str
    swing_type: str
    price: float
    pivot_timestamp: datetime
    confirmation_timestamp: datetime
    available_at: datetime
    bar_index: int


@dataclass(frozen=True)
class ChartBoundaryRecord:
    boundary_name: str  # NECKLINE, UPPER_TRENDLINE, LOWER_TRENDLINE, SUPPORT, RESISTANCE, RIM
    slope: float
    intercept: float
    start_bar_index: int
    end_bar_index: int
    start_price: float
    end_price: float
    residual_atr: float | None = None
    touches: int = 2


@dataclass
class ChartPatternResult:
    pattern_uid: str
    pattern_type: str
    category: ChartPatternCategory
    instrument: str
    timeframe: str
    direction_hypothesis: ChartPatternDirection
    status: ChartPatternStatus
    formation_start: datetime
    formation_end: datetime
    detected_at: datetime
    available_at: datetime
    confirmed_at: datetime | None = None
    invalidated_at: datetime | None = None
    expired_at: datetime | None = None
    breakout_timestamp: datetime | None = None
    breakout_direction: Literal["BULLISH", "BEARISH"] | None = None
    retest_status: str = "NONE"  # NONE, RETEST_PENDING, RETEST_CONFIRMED, RETEST_FAILED
    reference_boundary: float | None = None
    invalidation_level: float | None = None
    pattern_height: float | None = None
    geometry_score: float | None = None
    confidence_probability: float | None = None  # Always null in Phase 7
    volume_confirmation_status: str = "UNAVAILABLE"
    anchors: list[ChartAnchorRecord] = field(default_factory=list)
    boundaries: list[ChartBoundaryRecord] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    conflicting_evidence: list[str] = field(default_factory=list)
    pattern_version: str = "1.0.0"
    feature_version: str = "1.0.1"
    structure_version: str = "1.0.1"
    configuration_hash: str = ""
    dataset_version: str = "v1"
    detected_bar_index: int = 0
    confirmed_bar_index: int | None = None
    confirmation_window: int = 12
    retest_window: int = 6
    max_formation_age_bars: int = 120


@dataclass
class ChartLifecycleEventRecord:
    pattern_uid: str
    event_type: str  # DETECTED, BREAKOUT, CONFIRMED, RETEST_PENDING, RETEST_CONFIRMED, RETEST_FAILED, INVALIDATED, EXPIRED, POST_CONFIRMATION_FAILURE
    event_timestamp: datetime
    available_at: datetime
    previous_status: str | None
    new_status: ChartPatternStatus
    trigger_close: float | None = None
    reference_boundary: float | None = None
    evidence: list[str] = field(default_factory=list)


ChartDetectorFunc = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None]
