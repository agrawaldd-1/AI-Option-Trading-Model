import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator

DEFAULT_RISK_CONFIG_PATH = Path(__file__).resolve().parents[4] / "configs" / "risk.yaml"


class CapitalConfig(BaseModel):
    label: str
    initial_simulated_capital: float = Field(gt=0)
    risk_per_trade_pct: float = Field(gt=0, le=0.10)
    max_daily_loss_pct: float = Field(gt=0, le=0.25)
    max_weekly_loss_pct: float = Field(gt=0, le=0.50)
    max_portfolio_drawdown_pct: float = Field(gt=0, le=0.50)
    max_capital_exposure_pct: float = Field(gt=0, le=1.0)
    max_premium_exposure_pct: float = Field(gt=0, le=1.0)
    max_open_positions: int = Field(ge=1, le=20)
    max_trades_per_session: int = Field(ge=1, le=50)

    @model_validator(mode="after")
    def check_consistency(self) -> "CapitalConfig":
        if self.max_daily_loss_pct < self.risk_per_trade_pct:
            raise ValueError("max_daily_loss_pct must be >= risk_per_trade_pct")
        if self.max_weekly_loss_pct < self.max_daily_loss_pct:
            raise ValueError("max_weekly_loss_pct must be >= max_daily_loss_pct")
        if self.max_portfolio_drawdown_pct < self.max_weekly_loss_pct:
            raise ValueError("max_portfolio_drawdown_pct must be >= max_weekly_loss_pct")
        if self.max_premium_exposure_pct > self.max_capital_exposure_pct:
            raise ValueError("max_premium_exposure_pct cannot exceed max_capital_exposure_pct")
        return self


class CooldownConfig(BaseModel):
    max_consecutive_losses: int = Field(ge=1, le=20)
    cooldown_minutes: int = Field(ge=1, le=360)


class RiskRewardConfig(BaseModel):
    min_net_risk_reward: float = Field(ge=1.0, le=10.0)


class ContractFiltersConfig(BaseModel):
    min_option_premium: float = Field(gt=0)
    max_option_premium: float = Field(gt=0)
    max_bid_ask_spread_pct: float = Field(gt=0, le=0.25)
    min_contract_volume: int = Field(ge=0)
    min_contract_oi: int = Field(ge=0)
    require_verified_lot_size: bool = True

    @model_validator(mode="after")
    def check_premium_bounds(self) -> "ContractFiltersConfig":
        if self.max_option_premium <= self.min_option_premium:
            raise ValueError("max_option_premium must be > min_option_premium")
        return self


class SessionAndExpiryConfig(BaseModel):
    timezone: str = "Asia/Kolkata"
    entry_start_ist: str
    entry_cutoff_ist: str
    mandatory_square_off_ist: str
    allow_expiry_day_trades: bool = False
    expiry_day_cutoff_ist: str
    max_data_staleness_minutes: int = Field(ge=1, le=60)

    @model_validator(mode="after")
    def check_times(self) -> "SessionAndExpiryConfig":
        if not (self.entry_start_ist < self.entry_cutoff_ist < self.mandatory_square_off_ist):
            raise ValueError("Session times must satisfy entry_start_ist < entry_cutoff_ist < mandatory_square_off_ist")
        return self


class StopLossConfig(BaseModel):
    default_method: str
    fixed_pct: float = Field(gt=0, lt=1.0)
    atr_multiplier: float = Field(gt=0, le=10.0)
    min_premium_stop_pct: float = Field(gt=0, lt=1.0)
    max_premium_stop_pct: float = Field(gt=0, lt=1.0)
    max_holding_minutes: int = Field(ge=5, le=375)

    @model_validator(mode="after")
    def check_bounds(self) -> "StopLossConfig":
        if self.min_premium_stop_pct >= self.max_premium_stop_pct:
            raise ValueError("min_premium_stop_pct must be < max_premium_stop_pct")
        return self


class TargetsConfig(BaseModel):
    default_method: str
    risk_multiple: float = Field(gt=1.0, le=10.0)
    atr_expansion_multiplier: float = Field(gt=0.5, le=10.0)
    partial_booking_ratio: float = Field(gt=0, le=1.0)
    enable_breakeven_interface: bool = True
    enable_trailing_interface: bool = True


class TransactionCostsConfig(BaseModel):
    schedule_label: str
    brokerage_per_order_inr: float = Field(ge=0)
    stt_sell_pct: float = Field(ge=0, le=0.05)
    exchange_txn_pct: float = Field(ge=0, le=0.05)
    gst_on_charges_pct: float = Field(ge=0, le=0.50)
    sebi_turnover_pct: float = Field(ge=0, le=0.01)
    stamp_duty_buy_pct: float = Field(ge=0, le=0.01)


class SlippageConfig(BaseModel):
    entry_slippage_pct: float = Field(ge=0, le=0.10)
    exit_slippage_pct: float = Field(ge=0, le=0.10)
    adverse_gap_buffer_pct: float = Field(ge=0, le=0.20)


class KillSwitchConfig(BaseModel):
    fail_closed_on_missing_ml: bool = True
    auto_halt_on_daily_loss: bool = True
    auto_halt_on_drawdown: bool = True
    auto_halt_on_data_quality: bool = True
    require_authorized_reset: bool = True


class FrozenMLPinConfig(BaseModel):
    model_uid: str
    policy_version: str
    horizon_minutes: int = Field(ge=15, le=15)
    n_features: int = Field(ge=99, le=99)
    raw_threshold: float = Field(gt=0, lt=1.0)


class RiskConfig(BaseModel):
    version: str
    simulated_research_only: bool = True
    live_trading_enabled: bool = False
    execution_authorized: bool = False
    production_approved: bool = False
    capital: CapitalConfig
    cooldown: CooldownConfig
    risk_reward: RiskRewardConfig
    contract_filters: ContractFiltersConfig
    session_and_expiry: SessionAndExpiryConfig
    stop_loss: StopLossConfig
    targets: TargetsConfig
    transaction_costs: TransactionCostsConfig
    slippage: SlippageConfig
    kill_switch: KillSwitchConfig
    frozen_ml_pin: FrozenMLPinConfig

    @model_validator(mode="after")
    def enforce_safety_locks(self) -> "RiskConfig":
        if not self.simulated_research_only:
            raise ValueError("Phase 12 requires simulated_research_only=true")
        if self.live_trading_enabled or self.execution_authorized or self.production_approved:
            raise ValueError("Live trading, execution, and production approval must remain False in Phase 12")
        return self


def load_risk_config(config_path: Path | None = None) -> tuple[RiskConfig, str]:
    path = config_path or DEFAULT_RISK_CONFIG_PATH
    if not path.exists():
        alt = Path("/configs/risk.yaml")
        if alt.exists():
            path = alt
        else:
            raise FileNotFoundError(f"Risk config not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Risk config YAML must be a mapping")
    cfg = RiskConfig.model_validate(raw)
    cfg_hash = hashlib.sha256(json.dumps(cfg.model_dump(), sort_keys=True).encode("utf-8")).hexdigest()
    return cfg, cfg_hash
