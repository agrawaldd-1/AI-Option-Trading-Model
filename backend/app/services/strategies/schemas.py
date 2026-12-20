from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.services.strategies.base import DirectionalBias, SignalDecision, SignalLifecycleStatus


@dataclass(frozen=True)
class StrategyDefinition:
    strategy_name: str
    category: str
    description: str
    version: str = "1.0.0"


@dataclass
class StrategyCandidate:
    strategy_name: str
    direction: DirectionalBias
    decision: SignalDecision
    source_setup_type: str | None = None
    source_pattern_type: str | None = None
    quality_score: float = 0.0
    supporting_evidence: list[str] = field(default_factory=list)
    conflicting_evidence: list[str] = field(default_factory=list)


@dataclass
class ResearchSignalRecord:
    signal_uid: str
    strategy_name: str
    underlying: str
    timeframe: str
    decision: SignalDecision
    lifecycle_status: SignalLifecycleStatus
    signal_timestamp: datetime
    available_at: datetime
    expired_at: datetime | None = None
    invalidated_at: datetime | None = None
    daily_trend: DirectionalBias = "UNCERTAIN"
    htf_bias: DirectionalBias = "UNCERTAIN"
    volatility_regime: str = "UNCERTAIN"
    supporting_evidence: list[str] = field(default_factory=list)
    conflicting_evidence: list[str] = field(default_factory=list)
    rejection_reasons: list[str] = field(default_factory=list)
    metadata_json: dict[str, Any] = field(default_factory=dict)
    strategy_version: str = "1.0.0"
    configuration_hash: str = ""
    dataset_version: str = "v1"
    confidence_probability: None = None
    execution_authorized: bool = False
    generated_bar_index: int = 0
    ttl_bars: int = 6
