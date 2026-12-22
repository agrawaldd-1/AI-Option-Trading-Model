import hashlib
import json
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_BACKTESTING_CONFIG_PATH = Path(__file__).resolve().parents[4] / "configs" / "backtesting.yaml"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BacktestCapitalConfig(_StrictModel):
    label: str
    initial_simulated_capital: float = Field(gt=0)


class BacktestDateRangeConfig(_StrictModel):
    default_start_date_ist: date
    default_end_date_ist: date
    holdout_cutoff_date_ist: date

    @model_validator(mode="after")
    def check_dates(self) -> "BacktestDateRangeConfig":
        if self.default_start_date_ist >= self.default_end_date_ist:
            raise ValueError("default_start_date_ist must be < default_end_date_ist")
        if self.default_end_date_ist > self.holdout_cutoff_date_ist:
            raise ValueError("Default backtest date range cannot cross into independent holdout")
        return self


class BacktestExecutionConfig(_StrictModel):
    latency_seconds: int = Field(ge=0, le=300)
    quote_freshness_max_minutes: int = Field(ge=1, le=60)
    fill_policy: str
    missing_data_behavior: str
    ambiguity_policy: str
    allow_partial_fills_only_with_liquidity_evidence: bool = True
    supported_order_types: list[str]
    max_holding_minutes: int = Field(ge=5, le=375)
    mandatory_square_off_ist: str


class BacktestCostsConfig(_StrictModel):
    entry_slippage_pct: float = Field(ge=0, le=0.10)
    exit_slippage_pct: float = Field(ge=0, le=0.10)
    brokerage_per_order_inr: float = Field(ge=0)
    stt_sell_pct: float = Field(ge=0, le=0.05)
    exchange_txn_pct: float = Field(ge=0, le=0.05)
    gst_on_charges_pct: float = Field(ge=0, le=0.50)
    sebi_turnover_pct: float = Field(ge=0, le=0.01)
    stamp_duty_buy_pct: float = Field(ge=0, le=0.01)


class BacktestConfig(_StrictModel):
    version: str
    simulated_research_only: bool = True
    live_trading_enabled: bool = False
    execution_authorized: bool = False
    production_approved: bool = False
    underlying: str
    research_profile: str
    strategy_version: str
    frozen_ml_policy_version: str
    frozen_ml_model_uid: str
    frozen_ml_raw_threshold: float = Field(gt=0, lt=1.0)
    risk_config_version: str
    contract_selection_version: str
    random_seed: int = Field(ge=0)
    capital: BacktestCapitalConfig
    date_range: BacktestDateRangeConfig
    execution: BacktestExecutionConfig
    costs_and_slippage: BacktestCostsConfig

    @model_validator(mode="after")
    def enforce_safety_locks(self) -> "BacktestConfig":
        if not self.simulated_research_only:
            raise ValueError("Phase 13 requires simulated_research_only=true")
        if self.live_trading_enabled or self.execution_authorized or self.production_approved:
            raise ValueError("Live trading, execution, and production approval must remain False in Phase 13")
        return self


def load_backtesting_config(config_path: Path | None = None) -> tuple[BacktestConfig, str]:
    path = config_path or DEFAULT_BACKTESTING_CONFIG_PATH
    if not path.exists():
        alt = Path("/configs/backtesting.yaml")
        if alt.exists():
            path = alt
        else:
            raise FileNotFoundError(f"Backtesting config not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Backtesting config YAML must be a mapping")
    cfg = BacktestConfig.model_validate(raw)
    cfg_hash = hashlib.sha256(json.dumps(cfg.model_dump(mode="json"), sort_keys=True).encode("utf-8")).hexdigest()
    return cfg, cfg_hash
