import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class MLUpstreamVersionsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    features: str = "1.0.1"
    candlestick_patterns: str = "1.0.0"
    market_structure: str = "1.0.1"
    intraday_setups: str = "1.0.1"
    chart_patterns: str = "1.0.1"
    options_analysis: str = "1.0.1"
    volatility: str = "1.0.1"
    strategies: str = "1.0.3"


class ForecastHorizonConfig(BaseModel):
    model_config = {"extra": "forbid"}
    name: str = Field(min_length=2)
    bars: int = Field(ge=1, le=75)
    minutes: int = Field(ge=5, le=375)
    neutral_band_method: Literal["FIXED_PCT", "HISTORICAL_ATR", "VOLATILITY_ADJUSTED"] = "FIXED_PCT"
    neutral_threshold_pct: float = Field(gt=0.0, le=0.05)
    atr_multiplier: float = Field(gt=0.0, le=5.0)


class FeatureGroupsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    price_action: bool = True
    trend: bool = True
    momentum: bool = True
    volatility: bool = True
    price_levels: bool = True
    candlestick_patterns: bool = True
    chart_patterns: bool = True
    market_structure: bool = True
    intraday_setups: bool = True
    derivatives: bool = True
    session_context: bool = True
    market_breadth: bool = False
    sector_participation: bool = False
    directional_price: bool = False


class MLResearchProfileConfig(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool = True
    description: str = ""
    require_derivatives: bool = False
    require_directional_enrichment: bool = False
    require_live_feed: bool = False


class SplitPolicyConfig(BaseModel):
    model_config = {"extra": "forbid"}
    train_ratio: float = Field(gt=0.1, lt=0.9)
    validation_ratio: float = Field(gt=0.05, lt=0.5)
    calibration_ratio: float = Field(gt=0.05, lt=0.5)
    test_ratio: float = Field(gt=0.05, lt=0.5)
    embargo_bars: int = Field(ge=0, le=100)
    purge_overlapping_horizons: bool = True

    @model_validator(mode="after")
    def validate_ratios(self) -> "SplitPolicyConfig":
        total = self.train_ratio + self.validation_ratio + self.calibration_ratio + self.test_ratio
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Split ratios must sum to 1.0, got {total}")
        return self


class WalkForwardConfig(BaseModel):
    model_config = {"extra": "forbid"}
    n_folds: int = Field(ge=2, le=20)
    mode: Literal["EXPANDING", "ROLLING"] = "EXPANDING"
    min_train_sessions: int = Field(ge=10, le=1000)
    embargo_bars: int = Field(ge=0, le=100)


class MissingValuePolicyConfig(BaseModel):
    model_config = {"extra": "forbid"}
    mandatory_features_action: Literal["REJECT_SAMPLE"] = "REJECT_SAMPLE"
    optional_features_action: Literal["PRESERVE_FLAG"] = "PRESERVE_FLAG"
    vwap_when_zero_volume: Literal["UNAVAILABLE"] = "UNAVAILABLE"
    news_when_absent: Literal["UNAVAILABLE"] = "UNAVAILABLE"
    eod_derivatives_availability_ist: str = "18:00"
    max_daily_feature_age_trading_days: int = Field(default=3, ge=1, le=10)
    max_1h_feature_age_minutes: int = Field(default=90, ge=15, le=480)
    max_5m_feature_age_minutes: int = Field(default=10, ge=5, le=60)
    max_15m_feature_age_minutes: int = Field(default=30, ge=15, le=120)
    max_eod_derivatives_lag_trading_sessions: int = Field(default=2, ge=0, le=10)


class ModelFamilyConfig(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    enabled: bool = True
    priority: int = Field(ge=1, le=50)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)


class CalibrationConfig(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool = True
    methods: list[str]
    default_method: Literal["sigmoid", "isotonic"] = "sigmoid"
    probability_sum_tolerance: float = Field(gt=0.0, le=0.01)


class AcceptanceCriteriaConfig(BaseModel):
    model_config = {"extra": "forbid"}
    require_outperform_majority_macro_f1: bool = True
    require_outperform_majority_log_loss: bool = True
    require_valid_calibration: bool = True
    min_balanced_accuracy: float = Field(ge=0.0, le=1.0)
    max_ece: float = Field(gt=0.0, le=1.0)


class ResourceLimitsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    max_export_batch_rows: int = Field(ge=100, le=100000)
    max_local_memory_mb: int = Field(ge=256, le=32000)
    export_root_dir: str = "/data/ml_root/ml_exports"
    artifacts_root_dir: str = "/models/ml_artifacts"


class MLConfig(BaseModel):
    model_config = {"extra": "forbid"}
    version: str = "1.0.1"
    feature_schema_version: str = "1.0.1"
    label_schema_version: str = "1.0.0"
    dataset_version: str = "dataset_v1.0.1"
    underlying: str = "NIFTY"
    decision_timeframe: str = "5m"
    random_seed: int = 42
    upstream_versions: MLUpstreamVersionsConfig = Field(default_factory=MLUpstreamVersionsConfig)
    forecast_horizons: list[ForecastHorizonConfig]
    default_horizon: str = "15m"
    feature_groups: FeatureGroupsConfig = Field(default_factory=FeatureGroupsConfig)
    research_profiles: dict[str, MLResearchProfileConfig]
    split_policy: SplitPolicyConfig
    walk_forward: WalkForwardConfig
    missing_value_policy: MissingValuePolicyConfig = Field(default_factory=MissingValuePolicyConfig)
    model_families: list[ModelFamilyConfig]
    calibration: CalibrationConfig
    acceptance_criteria: AcceptanceCriteriaConfig
    resource_limits: ResourceLimitsConfig

    @model_validator(mode="after")
    def validate_horizons_and_profiles(self) -> "MLConfig":
        h_names = {h.name for h in self.forecast_horizons}
        if self.default_horizon not in h_names:
            raise ValueError(f"default_horizon '{self.default_horizon}' not in forecast_horizons")
        if "SPOT_RESEARCH_BASELINE" not in self.research_profiles:
            raise ValueError("SPOT_RESEARCH_BASELINE profile is required")
        return self

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def load_ml_config(path: Path | None = None) -> MLConfig:
    cfg_path = path or (
        Path("/configs/ml.yaml")
        if Path("/configs/ml.yaml").exists()
        else Path(__file__).resolve().parents[4] / "configs" / "ml.yaml"
    )
    if not cfg_path.exists():
        raise FileNotFoundError(f"ML config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("ML YAML config must be a mapping.")
    return MLConfig(**raw)
