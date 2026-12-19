from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

StructureState = Literal["BULLISH", "BEARISH", "SIDEWAYS", "TRANSITIONING", "UNCERTAIN"]
SwingType = Literal["SWING_HIGH", "SWING_LOW"]
ZoneType = Literal[
    "SUPPLY",
    "DEMAND",
    "BULLISH_OB",
    "BEARISH_OB",
    "BULLISH_FVG",
    "BEARISH_FVG",
    "REJECTION_BULLISH",
    "REJECTION_BEARISH",
]
ZoneStatus = Literal["CANDIDATE", "ACTIVE", "TESTED", "PARTIALLY_FILLED", "FILLED", "INVALIDATED", "EXPIRED"]


@dataclass
class SwingPointRecord:
    uid: str
    swing_type: SwingType
    price: float
    pivot_timestamp: datetime
    pivot_bar_index: int
    confirmation_timestamp: datetime
    available_at: datetime
    prominence_atr: float | None
    structure_label: str | None = None  # HH, HL, LH, LL, EQH, EQL
    is_broken: bool = False
    is_protected: bool = False
    evidence: list[str] = field(default_factory=list)


@dataclass
class StructureEventRecord:
    uid: str
    event_type: str  # HH, HL, LH, LL, EQH, EQL, BOS, CHOCH, LIQUIDITY_SWEEP, INDUCEMENT
    direction: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    origin_timestamp: datetime
    detected_at: datetime
    confirmed_at: datetime
    available_at: datetime
    reference_level: float
    break_price: float | None
    reference_swing_uid: str | None
    prior_structure: StructureState
    resulting_structure: StructureState
    status: str = "CONFIRMED"
    breach_depth: float | None = None
    rejection_strength: float | None = None
    sweep_kind: str | None = None  # SINGLE_CANDLE, MULTI_CANDLE_FAILED_BREAKOUT
    evidence: list[str] = field(default_factory=list)


@dataclass
class MarketZoneRecord:
    uid: str
    zone_type: ZoneType
    direction: Literal["BULLISH", "BEARISH"]
    zone_high: float
    zone_low: float
    origin_start_timestamp: datetime
    origin_end_timestamp: datetime
    detected_at: datetime
    confirmed_at: datetime
    available_at: datetime
    invalidation_level: float
    status: ZoneStatus = "ACTIVE"
    displacement_atr: float | None = None
    gap_points: float | None = None
    gap_atr: float | None = None
    fill_percentage: float = 0.0
    unfilled_high: float | None = None
    unfilled_low: float | None = None
    touch_count: int = 0
    first_touch_at: datetime | None = None
    last_touch_at: datetime | None = None
    invalidated_at: datetime | None = None
    expired_at: datetime | None = None
    created_bar_index: int = 0
    max_age_bars: int = 200
    related_event_uid: str | None = None
    evidence: list[str] = field(default_factory=list)


@dataclass
class ZoneEventRecord:
    zone_uid: str
    event_type: str  # CREATED, TESTED, PARTIALLY_FILLED, FILLED, INVALIDATED, EXPIRED
    event_timestamp: datetime
    available_at: datetime
    previous_status: str | None
    new_status: ZoneStatus
    fill_percentage: float
    evidence: list[str] = field(default_factory=list)


@dataclass
class StructureSnapshotRecord:
    timestamp: datetime
    available_at: datetime
    structure_state: StructureState
    last_swing_high: float | None
    last_swing_low: float | None
    protected_high: float | None
    protected_low: float | None
    premium_discount_zone: str  # PREMIUM, DISCOUNT, EQUILIBRIUM, OUTSIDE_RANGE, UNAVAILABLE
    range_high: float | None
    range_low: float | None
    range_midpoint: float | None
    range_available_at: datetime | None
