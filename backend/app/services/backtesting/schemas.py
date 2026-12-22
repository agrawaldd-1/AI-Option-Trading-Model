from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

BacktestMode = Literal[
    "HISTORICAL_DATA_ELIGIBILITY",
    "SYNTHETIC_EXECUTION_VALIDATION",
    "HISTORICAL_OPTIONS_BACKTEST",
]

EVENT_ORDER = (
    "MARKET_DATA_AVAILABLE",
    "STRATEGY_DECISION_AVAILABLE",
    "ML_DECISION_AVAILABLE",
    "RISK_EVALUATION",
    "VIRTUAL_ORDER_CREATED",
    "VIRTUAL_ORDER_ELIGIBLE",
    "FILL_OR_REJECTION",
    "POSITION_UPDATED",
    "EXIT_EVALUATION",
    "PORTFOLIO_UPDATED",
)


class SyntheticOptionBar(BaseModel):
    timestamp: datetime
    available_at: datetime
    contract_symbol: str
    option_type: Literal["CE", "PE"]
    strike_price: float = Field(gt=0)
    expiry_date: date
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    volume: int = Field(ge=0)
    open_interest: int = Field(ge=0)
    executable_bid_size: int | None = None
    executable_ask_size: int | None = None
    lot_size: int = Field(gt=0)
    lot_size_verified: bool = True
    spot_price: float = Field(gt=0)
    atr_5m: float = Field(default=25.0, gt=0)
    volatility_regime: str = "NORMAL"
    trend_regime: str = "BULLISH"
    strategy_name: str = "ORB_BREAKOUT"
    strategy_direction: Literal["BUY_CE", "BUY_PE", "NO_TRADE"] = "BUY_CE"
    source_episode_key: str = "SYNTH_EP_1"
    raw_movement_score: float = 0.45
    missing_exit_quote: bool = False


class BacktestRunRequest(BaseModel):
    mode: BacktestMode = "HISTORICAL_DATA_ELIGIBILITY"
    start_date_ist: date | None = None
    end_date_ist: date | None = None
    batch_size: int = Field(default=500, ge=10, le=2000)
    max_rows: int | None = Field(default=None, ge=1, le=50000)
    synthetic_bars: list[SyntheticOptionBar] | None = None
    run_stress_tests: bool = True
    run_benchmarks: bool = True
    notes: str | None = None
