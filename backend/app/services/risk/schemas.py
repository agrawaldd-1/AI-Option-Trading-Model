from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class OptionContractQuoteInput(BaseModel):
    contract_symbol: str
    option_type: Literal["CE", "PE"]
    strike_price: float = Field(gt=0)
    expiry_date: date
    ltp: float | None = None
    bid: float | None = None
    ask: float | None = None
    volume: int | None = None
    open_interest: int | None = None
    lot_size: int | None = None
    lot_size_verified: bool = False
    quote_timestamp: datetime | None = None
    is_eod_only: bool = False
    data_quality_status: str = "VALID"


class SpotContextInput(BaseModel):
    spot_price: float = Field(gt=0)
    atr_5m: float | None = None
    swing_low: float | None = None
    swing_high: float | None = None
    structure_invalidation_level: float | None = None
    support_level: float | None = None
    resistance_level: float | None = None
    liquidity_zone_target: float | None = None
    delta_estimate: float = Field(default=0.5, gt=0.05, le=1.0)
    data_quality_status: str = "VALID"


class RiskEvaluationRequest(BaseModel):
    mode: Literal["SYNTHETIC_DIAGNOSTIC", "AUTHORITATIVE_RESEARCH", "HISTORICAL_REPLAY"] = "SYNTHETIC_DIAGNOSTIC"
    account_uid: str = "SIM_RESEARCH_DEFAULT"
    as_of_timestamp: datetime
    decision_timestamp: datetime
    available_at: datetime
    strategy_name: str
    strategy_direction: Literal["BUY_CE", "BUY_PE", "NO_TRADE"]
    source_episode_key: str
    ml_decision: dict[str, Any]
    contract: OptionContractQuoteInput | None = None
    spot_context: SpotContextInput | None = None
    stop_loss_method: str | None = None
    target_method: str | None = None
