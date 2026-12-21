from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

MovementLabel = Literal["UP", "DOWN", "SIDEWAYS"]
MLResearchProfile = Literal[
    "SPOT_RESEARCH_BASELINE",
    "DERIVATIVES_ENRICHED_RESEARCH",
    "LIVE_ENRICHED_RESEARCH",
]
ModelApprovalStatus = Literal[
    "REGISTERED",
    "TRAINED",
    "VALIDATED",
    "REJECTED",
    "APPROVED_FOR_RESEARCH",
    "DEPRECATED",
]


@dataclass(frozen=True)
class MLFeatureDefinitionSpec:
    feature_name: str
    dtype: str
    source_module: str
    timeframe: str
    calculation_rule: str
    availability_rule: str
    warmup_bars: int
    missing_policy: str
    required: bool
    schema_version: str = "1.0.0"


@dataclass
class MLPointInTimeSample:
    decision_timestamp: datetime
    available_at: datetime
    session_date_ist: str
    features: dict[str, float | int | None]
    source_record_ids: dict[str, Any] = field(default_factory=dict)
    missing_optional_flags: dict[str, int] = field(default_factory=dict)


@dataclass
class MLLabelRecord:
    decision_timestamp: datetime
    label_start_time: datetime
    label_end_time: datetime
    horizon_name: str
    horizon_bars: int
    forward_return: float
    neutral_threshold: float
    movement_label: MovementLabel
    mfe: float
    mae: float
    future_range_pct: float
