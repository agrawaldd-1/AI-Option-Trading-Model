import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class OptionsSourceVersionsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    market_data: str = "v1"
    features: str = "1.0.1"


class OperatingModesConfig(BaseModel):
    model_config = {"extra": "forbid"}
    default: Literal["HISTORICAL_EOD_RESEARCH", "LIVE_QUOTE_ANALYSIS"] = "HISTORICAL_EOD_RESEARCH"
    live_quote_enabled: bool = False

    @model_validator(mode="after")
    def validate_live_guard(self) -> "OperatingModesConfig":
        if self.default == "LIVE_QUOTE_ANALYSIS" and not self.live_quote_enabled:
            raise ValueError("LIVE_QUOTE_ANALYSIS cannot be default when live_quote_enabled is false.")
        return self


class EodPublicationConfig(BaseModel):
    model_config = {"extra": "forbid"}
    availability_ist_hour: int = Field(ge=15, le=23)
    availability_ist_minute: int = Field(ge=0, le=59)
    assumption_label: str = Field(min_length=3)


class ChainCoverageConfig(BaseModel):
    model_config = {"extra": "forbid"}
    min_strikes_for_complete: int = Field(ge=2, le=200)
    min_ce_pe_pair_ratio: float = Field(gt=0.0, le=1.0)
    require_both_sides_for_complete: bool = True


class QuoteStalenessConfig(BaseModel):
    model_config = {"extra": "forbid"}
    max_live_quote_age_seconds: int = Field(ge=1, le=300)
    max_eod_lagged_sessions: int = Field(ge=1, le=10)


class OiAnalysisConfig(BaseModel):
    model_config = {"extra": "forbid"}
    materiality_oi_change_pct: float = Field(gt=0.0, le=5.0)
    materiality_min_abs_oi_change: int = Field(ge=1)
    materiality_price_change_pct: float = Field(gt=0.0, le=5.0)
    top_n_concentration_strikes: int = Field(ge=1, le=25)
    atm_region_pct: float = Field(gt=0.0, le=0.25)


class PcrConfig(BaseModel):
    model_config = {"extra": "forbid"}
    near_atm_strike_band_pct: float = Field(gt=0.0, le=0.25)
    min_coverage_ratio_for_comparison: float = Field(gt=0.0, le=1.0)


class PricingConfig(BaseModel):
    model_config = {"extra": "forbid"}
    model: Literal["BLACK_SCHOLES_MERTON", "BLACK_76"] = "BLACK_SCHOLES_MERTON"
    risk_free_rate_annual: float = Field(ge=0.0, le=0.25)
    risk_free_rate_source: str = Field(min_length=3)
    dividend_yield_annual: float = Field(ge=0.0, le=0.25)
    dividend_yield_source: str = Field(min_length=3)
    day_count_basis: float = Field(gt=0.0, le=366.0)
    expiry_close_ist_hour: int = Field(ge=9, le=16)
    expiry_close_ist_minute: int = Field(ge=0, le=59)
    iv_min_vol: float = Field(gt=0.0, le=1.0)
    iv_max_vol: float = Field(gt=0.5, le=20.0)
    iv_tolerance: float = Field(gt=0.0, le=1.0e-2)
    iv_max_iterations: int = Field(ge=10, le=500)
    min_time_to_expiry_years: float = Field(gt=0.0, le=0.01)
    atm_max_distance_pct: float = Field(default=0.03, gt=0.0, le=0.25)

    @model_validator(mode="after")
    def validate_iv_bounds(self) -> "PricingConfig":
        if self.iv_max_vol <= self.iv_min_vol:
            raise ValueError("iv_max_vol must exceed iv_min_vol.")
        return self


class OptionsAnalysisConfig(BaseModel):
    model_config = {"extra": "forbid"}
    version: str = "1.0.0"
    underlying: str = "NIFTY"
    source_versions: OptionsSourceVersionsConfig = Field(default_factory=OptionsSourceVersionsConfig)
    operating_modes: OperatingModesConfig = Field(default_factory=OperatingModesConfig)
    eod_publication: EodPublicationConfig
    chain_coverage: ChainCoverageConfig
    quote_staleness: QuoteStalenessConfig
    oi_analysis: OiAnalysisConfig
    pcr: PcrConfig
    pricing: PricingConfig

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


class EligibilityConfig(BaseModel):
    model_config = {"extra": "forbid"}
    allowed_underlyings: list[str] = Field(min_length=1)
    require_unexpired: bool = True
    require_valid_metadata: bool = True
    require_lot_size_for_execution: bool = True
    require_contemporaneous_quotes_for_execution: bool = True
    max_quote_staleness_seconds: int = Field(ge=1, le=300)
    max_spread_pct: float = Field(gt=0.0, le=1.0)
    min_volume_eod: int = Field(ge=0)
    min_open_interest: int = Field(ge=0)
    min_delta_abs: float = Field(ge=0.0, le=1.0)
    max_delta_abs: float = Field(ge=0.0, le=1.0)
    min_iv: float = Field(ge=0.0, le=5.0)
    max_iv: float = Field(gt=0.0, le=10.0)
    min_days_to_expiry: int = Field(ge=0, le=365)
    max_days_to_expiry: int = Field(ge=0, le=365)
    require_positive_premium: bool = True
    max_capital_allocation_pct: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_ranges(self) -> "EligibilityConfig":
        if self.max_delta_abs < self.min_delta_abs:
            raise ValueError("max_delta_abs must be >= min_delta_abs.")
        if self.max_iv <= self.min_iv:
            raise ValueError("max_iv must exceed min_iv.")
        if self.max_days_to_expiry < self.min_days_to_expiry:
            raise ValueError("max_days_to_expiry must be >= min_days_to_expiry.")
        return self


class RankingWeightsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    delta_suitability: float = Field(ge=0.0, le=1.0)
    moneyness: float = Field(ge=0.0, le=1.0)
    spread_quality: float = Field(ge=0.0, le=1.0)
    volume: float = Field(ge=0.0, le=1.0)
    open_interest: float = Field(ge=0.0, le=1.0)
    iv_suitability: float = Field(ge=0.0, le=1.0)
    theta_exposure: float = Field(ge=0.0, le=1.0)
    time_to_expiry: float = Field(ge=0.0, le=1.0)
    affordability: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_weights_sum(self) -> "RankingWeightsConfig":
        total = (
            self.delta_suitability
            + self.moneyness
            + self.spread_quality
            + self.volume
            + self.open_interest
            + self.iv_suitability
            + self.theta_exposure
            + self.time_to_expiry
            + self.affordability
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Ranking weights must sum to 1.0 (got {total:.6f}).")
        return self


class RankingConfig(BaseModel):
    model_config = {"extra": "forbid"}
    target_delta_abs: float = Field(gt=0.0, lt=1.0)
    delta_tolerance: float = Field(default=0.50, gt=0.0, le=1.0)
    moneyness_band_pct: float = Field(default=0.05, gt=0.0, le=0.5)
    volume_scale: float = Field(default=100000.0, gt=0.0)
    oi_scale: float = Field(default=500000.0, gt=0.0)
    iv_reference: float = Field(default=0.18, gt=0.0, le=2.0)
    iv_tolerance: float = Field(default=0.50, gt=0.0, le=2.0)
    theta_ratio_scale: float = Field(default=0.10, gt=0.0, le=1.0)
    weights: RankingWeightsConfig


class ContractSelectionConfig(BaseModel):
    model_config = {"extra": "forbid"}
    version: str = "1.0.0"
    underlying: str = "NIFTY"
    eligibility: EligibilityConfig
    ranking: RankingConfig

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _resolve_config_path(filename: str) -> Path:
    container_path = Path("/configs") / filename
    if container_path.exists():
        return container_path
    return Path(__file__).resolve().parents[4] / "configs" / filename


def load_options_analysis_config(path: Path | None = None) -> OptionsAnalysisConfig:
    cfg_path = path or _resolve_config_path("options_analysis.yaml")
    if not cfg_path.exists():
        raise FileNotFoundError(f"Options analysis config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Options analysis YAML config must be a mapping.")
    return OptionsAnalysisConfig(**raw)


def load_contract_selection_config(path: Path | None = None) -> ContractSelectionConfig:
    cfg_path = path or _resolve_config_path("contract_selection.yaml")
    if not cfg_path.exists():
        raise FileNotFoundError(f"Contract selection config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Contract selection YAML config must be a mapping.")
    return ContractSelectionConfig(**raw)
