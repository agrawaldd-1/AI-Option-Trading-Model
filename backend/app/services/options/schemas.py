from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.options.base import (
    ChainCoverageStatus,
    EligibilityStatus,
    OperatingMode,
    SelectionStatus,
)


class CanonicalOptionContract(BaseModel):
    """Canonical normalized option contract observation with strict provenance and null-preserving unavailable fields."""

    underlying: str
    instrument_id: int
    provider_instrument_id: str
    expiry: date
    strike: float
    option_type: Literal["CE", "PE"]
    lot_size: int | None = None
    tick_size: float | None = None
    exchange_timestamp: datetime
    available_at: datetime
    snapshot_id: str
    last_traded_price: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    settlement_price: float | None = None
    bid_price: float | None = None
    ask_price: float | None = None
    bid_quantity: int | None = None
    ask_quantity: int | None = None
    volume: int | None = None
    open_interest: int | None = None
    change_in_open_interest: int | None = None
    implied_volatility: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    pricing_model: str | None = None
    data_source: str
    data_quality: str
    tradability_status: str

    # Provenance & assumptions
    dataset_version: str | None = None
    configuration_version: str = "1.0.0"
    instrument_metadata_version: str | None = None
    source_type: str = "HISTORICAL_EOD"
    original_units: dict[str, str] = Field(
        default_factory=lambda: {"strike": "points", "premium": "INR", "volume": "contracts", "open_interest": "contracts"}
    )
    derived_field_availability: dict[str, bool] = Field(default_factory=dict)
    estimation_assumptions: dict[str, Any] = Field(default_factory=dict)
    is_lagged_context: bool = False


class CanonicalOptionChainSnapshot(BaseModel):
    """Expiry-wise daily or live options chain snapshot."""

    snapshot_id: str
    operating_mode: OperatingMode
    trading_date: date
    underlying: str
    expiry: date
    exchange_timestamp: datetime
    available_at: datetime
    spot_price: float | None = None
    spot_available_at: datetime | None = None
    coverage_status: ChainCoverageStatus
    ce_count: int
    pe_count: int
    strike_count: int
    data_source: str
    dataset_version: str | None = None
    configuration_version: str = "1.0.0"
    is_lagged_context: bool = False
    contracts: list[CanonicalOptionContract] = Field(default_factory=list)
    validation_issues: list[str] = Field(default_factory=list)


class CandidateEligibilityResult(BaseModel):
    instrument_id: int
    provider_instrument_id: str
    expiry: date
    strike: float
    option_type: Literal["CE", "PE"]
    eligibility_status: EligibilityStatus
    affordability_status: Literal["AFFORDABLE", "UNAFFORDABLE", "UNKNOWN"] = "UNKNOWN"
    research_score: float | None = None
    rejection_reasons: list[str] = Field(default_factory=list)
    supporting_evidence: dict[str, Any] = Field(default_factory=dict)


class ContractSelectionResponse(BaseModel):
    selection_status: SelectionStatus
    operating_mode: OperatingMode
    underlying: str
    requested_option_type: Literal["CE", "PE"] | None = None
    decision_timestamp: datetime | None = None
    snapshot_available_at: datetime | None = None
    selected_contract: CandidateEligibilityResult | None = None
    research_candidates: list[CandidateEligibilityResult] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    confidence_probability: None = None
    configuration_version: str = "1.0.0"
    dataset_version: str | None = None
    execution_authorized: bool = False
