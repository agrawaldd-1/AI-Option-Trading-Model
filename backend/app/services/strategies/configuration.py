import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator


class StrategySourceVersionsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    features: str = "1.0.1"
    candlestick_patterns: str = "1.0.0"
    market_structure: str = "1.0.1"
    intraday_setups: str = "1.0.1"
    chart_patterns: str = "1.0.1"
    options_analysis: str = "1.0.1"
    volatility: str = "1.0.1"


class ResearchProfileConfig(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool = True
    description: str = ""
    require_derivatives_context: bool = False
    require_live_execution_feed: bool = False


class StrategySessionPolicyConfig(BaseModel):
    model_config = {"extra": "forbid"}
    strict_intraday_expiry_ist: str = "15:30"
    signal_ttl_bars: int = Field(ge=1, le=50)
    cooldown_bars_same_direction: int = Field(ge=0, le=30)


class StrategyQualityGatesConfig(BaseModel):
    model_config = {"extra": "forbid"}
    require_valid_bar: bool = True
    require_daily_and_1h_context: bool = True
    require_5m_features: bool = True
    require_fresh_market_context: bool = True
    max_market_context_age_minutes: int = Field(default=15, ge=1, le=120)
    max_daily_feature_age_trading_days: int = Field(default=3, ge=1, le=10)
    max_1h_feature_age_minutes: int = Field(default=90, ge=15, le=480)
    max_5m_feature_age_minutes: int = Field(default=10, ge=5, le=60)
    max_eod_derivatives_lag_trading_sessions: int = Field(default=2, ge=0, le=10)
    block_on_extreme_volatility: bool = True
    block_on_critical_event_risk: bool = True
    allow_htf_neutral_for_countertrend: bool = True
    require_genuine_volume_for_vwap: bool = True


class StrategyRuleConfig(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool = True
    category: str = Field(min_length=2)
    priority: int = Field(default=5, ge=1, le=100)
    evidence_group: str = Field(default="GENERAL", min_length=2)
    setup_types: list[str] = Field(default_factory=list)
    require_htf_alignment: bool = True
    allow_countertrend_neutral_htf: bool = False
    require_5m_confirmation: bool = True
    requires_vwap: bool = False
    min_setup_quality: float = Field(ge=0.0, le=1.0)


KNOWN_STRATEGIES = frozenset({
    "OPENING_RANGE_BREAKOUT",
    "PDH_PDL_BREAKOUT",
    "BREAKOUT_RETEST",
    "TREND_PULLBACK",
    "FALSE_BREAKOUT_REVERSAL",
    "CHART_PATTERN_BREAKOUT",
    "GAP_FADE_OR_CONTINUATION",
    "CPR_PIVOT_REACTION",
    "RANGE_BREAKOUT",
})


class StrategiesConfig(BaseModel):
    model_config = {"extra": "forbid"}
    version: str = "1.0.2"
    underlying: str = "NIFTY"
    source_versions: StrategySourceVersionsConfig = Field(default_factory=StrategySourceVersionsConfig)
    primary_timeframe: str = "5m"
    setup_timeframe: str = "15m"
    htf_bias_timeframe: str = "1h"
    daily_trend_timeframe: str = "1d"
    research_profiles: dict[str, ResearchProfileConfig] = Field(default_factory=dict)
    session_policy: StrategySessionPolicyConfig
    quality_gates: StrategyQualityGatesConfig
    strategies: dict[str, StrategyRuleConfig]

    @model_validator(mode="after")
    def validate_strategy_names(self) -> "StrategiesConfig":
        unknown = [k for k in self.strategies if k not in KNOWN_STRATEGIES]
        if unknown:
            raise ValueError(f"Unknown strategy name(s): {', '.join(sorted(unknown))}")
        return self

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def load_strategies_config(path: Path | None = None) -> StrategiesConfig:
    cfg_path = path or (
        Path("/configs/strategies.yaml")
        if Path("/configs/strategies.yaml").exists()
        else Path(__file__).resolve().parents[4] / "configs" / "strategies.yaml"
    )
    if not cfg_path.exists():
        raise FileNotFoundError(f"Strategies config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Strategies YAML config must be a mapping.")
    return StrategiesConfig(**raw)
