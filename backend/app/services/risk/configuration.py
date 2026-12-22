import hashlib
import json
from datetime import datetime, time
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULT_RISK_CONFIG_PATH = Path(__file__).resolve().parents[4] / "configs" / "risk.yaml"
ALLOWED_STOP_LOSS_METHODS = frozenset(
    {"FIXED_PCT", "ATR", "MARKET_STRUCTURE", "SWING", "OPTION_PREMIUM", "HYBRID", "TIME_BASED"}
)
ALLOWED_TARGET_METHODS = frozenset(
    {"RISK_MULTIPLE", "ATR_EXPANSION", "SWING", "SUPPORT_RESISTANCE", "LIQUIDITY_ZONE", "OPTION_PREMIUM"}
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CapitalConfig(_StrictModel):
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


class CooldownConfig(_StrictModel):
    max_consecutive_losses: int = Field(ge=1, le=20)
    cooldown_minutes: int = Field(ge=1, le=360)


class RiskRewardConfig(_StrictModel):
    min_net_risk_reward: float = Field(ge=1.0, le=10.0)


class ContractFiltersConfig(_StrictModel):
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


class SessionAndExpiryConfig(_StrictModel):
    timezone: str = "Asia/Kolkata"
    entry_start_ist: str
    entry_cutoff_ist: str
    mandatory_square_off_ist: str
    allow_expiry_day_trades: bool = False
    expiry_day_cutoff_ist: str
    max_data_staleness_minutes: int = Field(ge=1, le=60)

    @field_validator("entry_start_ist", "entry_cutoff_ist", "mandatory_square_off_ist", "expiry_day_cutoff_ist")
    @classmethod
    def validate_hhmm(cls, v: str) -> str:
        datetime.strptime(v, "%H:%M")
        return v

    @model_validator(mode="after")
    def check_times(self) -> "SessionAndExpiryConfig":
        t_start = datetime.strptime(self.entry_start_ist, "%H:%M").time()
        t_cut = datetime.strptime(self.entry_cutoff_ist, "%H:%M").time()
        t_sq = datetime.strptime(self.mandatory_square_off_ist, "%H:%M").time()
        t_exp = datetime.strptime(self.expiry_day_cutoff_ist, "%H:%M").time()
        if not (time(9, 15) <= t_start < t_cut < t_sq <= time(15, 30)):
            raise ValueError("Session times must satisfy 09:15 <= entry_start < entry_cutoff < mandatory_square_off <= 15:30")
        if not (time(9, 15) <= t_exp <= t_sq):
            raise ValueError("expiry_day_cutoff_ist must be within [09:15, mandatory_square_off_ist]")
        return self


class StopLossConfig(_StrictModel):
    default_method: str
    fixed_pct: float = Field(gt=0, lt=1.0)
    atr_multiplier: float = Field(gt=0, le=10.0)
    min_premium_stop_pct: float = Field(gt=0, lt=1.0)
    max_premium_stop_pct: float = Field(gt=0, lt=1.0)
    max_holding_minutes: int = Field(ge=5, le=375)

    @field_validator("default_method")
    @classmethod
    def check_sl_method(cls, v: str) -> str:
        if v.upper() not in ALLOWED_STOP_LOSS_METHODS:
            raise ValueError(f"Unsupported stop_loss.default_method: {v}")
        return v.upper()

    @model_validator(mode="after")
    def check_bounds(self) -> "StopLossConfig":
        if self.min_premium_stop_pct >= self.max_premium_stop_pct:
            raise ValueError("min_premium_stop_pct must be < max_premium_stop_pct")
        return self


class TargetsConfig(_StrictModel):
    default_method: str
    risk_multiple: float = Field(gt=1.0, le=10.0)
    atr_expansion_multiplier: float = Field(gt=0.5, le=10.0)
    partial_booking_ratio: float = Field(gt=0, le=1.0)
    enable_breakeven_interface: bool = True
    enable_trailing_interface: bool = True

    @field_validator("default_method")
    @classmethod
    def check_target_method(cls, v: str) -> str:
        if v.upper() not in ALLOWED_TARGET_METHODS:
            raise ValueError(f"Unsupported targets.default_method: {v}")
        return v.upper()


class TransactionCostsConfig(_StrictModel):
    schedule_label: str
    brokerage_per_order_inr: float = Field(ge=0)
    stt_sell_pct: float = Field(ge=0, le=0.05)
    exchange_txn_pct: float = Field(ge=0, le=0.05)
    gst_on_charges_pct: float = Field(ge=0, le=0.50)
    sebi_turnover_pct: float = Field(ge=0, le=0.01)
    stamp_duty_buy_pct: float = Field(ge=0, le=0.01)


class SlippageConfig(_StrictModel):
    entry_slippage_pct: float = Field(ge=0, le=0.10)
    exit_slippage_pct: float = Field(ge=0, le=0.10)
    adverse_gap_buffer_pct: float = Field(ge=0, le=0.20)


class KillSwitchConfig(_StrictModel):
    fail_closed_on_missing_ml: bool = True
    auto_halt_on_daily_loss: bool = True
    auto_halt_on_drawdown: bool = True
    auto_halt_on_data_quality: bool = True
    require_authorized_reset: bool = True


class FrozenMLPinConfig(_StrictModel):
    model_uid: str
    policy_version: str
    horizon_minutes: int = Field(ge=15, le=15)
    n_features: int = Field(ge=99, le=99)
    raw_threshold: float = Field(gt=0, lt=1.0)


class RiskConfig(_StrictModel):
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
        try:
            from app.services.ml.frozen_policy import load_frozen_research_policy

            pol = load_frozen_research_policy()
            cand = pol["primary_candidate"]
            op = pol["operating_point"]
            if self.frozen_ml_pin.model_uid != cand["model_uid"]:
                raise ValueError("frozen_ml_pin.model_uid does not match frozen ML policy")
            if self.frozen_ml_pin.policy_version != pol["policy_version"]:
                raise ValueError("frozen_ml_pin.policy_version does not match frozen ML policy")
            if abs(self.frozen_ml_pin.raw_threshold - float(op["threshold_value"])) > 1e-12:
                raise ValueError("frozen_ml_pin.raw_threshold does not match frozen ML policy")
        except FileNotFoundError:
            pass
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
