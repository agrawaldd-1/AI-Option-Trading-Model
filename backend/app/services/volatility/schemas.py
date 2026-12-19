from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.services.volatility.base import IvRvClassification, VixTrendState, VolatilityRegime


class VixAnalysisResult(BaseModel):
    vix_value: float | None = None
    previous_session_close: float | None = None
    abs_change: float | None = None
    pct_change: float | None = None
    intraday_change: float | None = None
    log_return: float | None = None
    ma_short: float | None = None
    ma_long: float | None = None
    momentum: float | None = None
    acceleration: float | None = None
    rolling_std: float | None = None
    rolling_zscore: float | None = None
    rolling_percentile: float | None = None
    trend_state: VixTrendState = "UNKNOWN"
    is_expanding: bool | None = None
    nifty_vix_correlation: float | None = None
    vix_available_at: datetime | None = None
    is_stale: bool = False


class RealizedVolatilityResult(BaseModel):
    log_return: float | None = None
    rv_by_window: dict[str, float | None] = Field(default_factory=dict)
    primary_rv: float | None = None
    atr_14: float | None = None
    atr_pct: float | None = None
    bollinger_bandwidth: float | None = None
    rolling_variance: float | None = None
    rv_percentile: float | None = None
    rv_zscore: float | None = None
    expansion_ratio: float | None = None
    is_expanding: bool | None = None
    is_warmup: bool = True


class ImpliedVolatilityContext(BaseModel):
    atm_iv: float | None = None
    atm_call_iv: float | None = None
    atm_put_iv: float | None = None
    call_put_iv_diff: float | None = None
    iv_skew: float | None = None
    near_term_iv: float | None = None
    next_term_iv: float | None = None
    term_structure_spread: float | None = None
    iv_percentile: float | None = None
    iv_rank: float | None = None
    iv_minus_rv: float | None = None
    iv_rv_ratio: float | None = None
    iv_rv_classification: IvRvClassification = "UNAVAILABLE"
    expected_move_points: float | None = None
    expected_move_pct: float | None = None
    reference_spot: float | None = None
    expiry: str | None = None
    maturity_bucket: str | None = None
    remaining_dte: int | None = None
    atm_iv_coverage: str = "UNAVAILABLE"
    iv_available_at: datetime | None = None
    is_lagged_eod: bool = False
    assumptions: str | None = None


class VolatilityRegimeResult(BaseModel):
    regime: VolatilityRegime
    classification_timestamp: datetime
    supporting_evidence: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    available_features: list[str] = Field(default_factory=list)
    missing_features: list[str] = Field(default_factory=list)
    reference_window_details: dict[str, Any] = Field(default_factory=dict)
    configuration_version: str = "1.0.0"
    dataset_version: str | None = None
    data_quality_status: str = "INCOMPLETE"
    confidence_probability: None = None
