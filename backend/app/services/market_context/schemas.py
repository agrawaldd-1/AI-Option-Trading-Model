from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.events.schemas import EventRiskLevel
from app.services.news.schemas import SentimentLabel
from app.services.volatility.base import VixTrendState, VolatilityRegime


class MarketContextSnapshotSchema(BaseModel):
    underlying: str = "NIFTY"
    timeframe: str = "1d"
    as_of: datetime
    volatility_regime: VolatilityRegime = "UNCERTAIN"
    vix_value: float | None = None
    vix_trend: VixTrendState = "UNKNOWN"
    realized_volatility: float | None = None
    atm_iv: float | None = None
    iv_percentile: float | None = None
    iv_rv_ratio: float | None = None
    expected_move_points: float | None = None
    news_sentiment: SentimentLabel = "UNKNOWN"
    event_risk: EventRiskLevel = "UNKNOWN"
    data_quality: Literal["COMPLETE", "INCOMPLETE", "STALE", "UNAVAILABLE"] = "INCOMPLETE"
    freshness_metadata: dict[str, Any] = Field(default_factory=dict)
    evidence: list[str] = Field(default_factory=list)
    unavailable_features: list[str] = Field(default_factory=list)
    configuration_version: str = "1.0.0"
    dataset_version: str | None = None
    confidence_probability: None = None
    execution_authorized: bool = False
