import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class SetupSourceVersionsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    features: str = "1.0.1"
    candlestick_patterns: str = "1.0.0"
    market_structure: str = "1.0.0"


class OpeningRangeConfig(BaseModel):
    model_config = {"extra": "forbid"}
    duration_minutes: Literal[15, 30] = 15
    require_complete_range: bool = True


class SetupLifecycleConfig(BaseModel):
    model_config = {"extra": "forbid"}
    reset_at_session_close: bool = True
    missing_data_policy: Literal["UNAVAILABLE"] = "UNAVAILABLE"
    ambiguous_bar_policy: Literal["MARK_AMBIGUOUS", "INVALIDATED"] = "MARK_AMBIGUOUS"
    default_confirmation_window: int = Field(default=3, ge=1, le=20)
    max_active_age_bars: int = Field(default=30, ge=1, le=200)


class VWAPSetupsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool = True
    require_genuine_volume: bool = True
    allow_unvalidated_proxy: bool = False


class SetupRuleConfig(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool = True
    supported_timeframes: list[str] = Field(default_factory=lambda: ["5m", "15m"])
    confirmation_window: int = Field(default=3, ge=1, le=20)
    min_break_atr: float | None = Field(default=None, ge=0.0, le=5.0)
    retest_tolerance_atr: float | None = Field(default=None, gt=0.0, le=5.0)
    lookback_break_bars: int | None = Field(default=None, ge=2, le=50)
    reclaim_window_bars: int | None = Field(default=None, ge=1, le=20)
    range_lookback_bars: int | None = Field(default=None, ge=3, le=100)
    max_range_atr: float | None = Field(default=None, gt=0.0, le=20.0)
    vwap_proximity_atr: float | None = Field(default=None, gt=0.0, le=5.0)
    min_gap_pct: float | None = Field(default=None, gt=0.0, le=20.0)
    level_proximity_atr: float | None = Field(default=None, gt=0.0, le=5.0)
    pullback_atr_min: float | None = Field(default=None, ge=0.0, le=10.0)
    pullback_atr_max: float | None = Field(default=None, gt=0.0, le=20.0)


class IntradaySetupsConfig(BaseModel):
    model_config = {"extra": "forbid"}

    version: str = "1.0.0"
    supported_timeframes: list[str] = Field(default_factory=lambda: ["5m", "15m", "1h", "1d"])
    source_versions: SetupSourceVersionsConfig = Field(default_factory=SetupSourceVersionsConfig)
    opening_range: OpeningRangeConfig = Field(default_factory=OpeningRangeConfig)
    setup_lifecycle: SetupLifecycleConfig = Field(default_factory=SetupLifecycleConfig)
    vwap_setups: VWAPSetupsConfig = Field(default_factory=VWAPSetupsConfig)
    setups: dict[str, SetupRuleConfig]

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _default_setups_config_path() -> Path:
    container_path = Path("/configs/intraday_setups.yaml")
    if container_path.exists():
        return container_path
    return Path(__file__).resolve().parents[4] / "configs" / "intraday_setups.yaml"


def load_intraday_setups_config(path: Path | None = None) -> IntradaySetupsConfig:
    cfg_path = path or _default_setups_config_path()
    if not cfg_path.exists():
        raise FileNotFoundError(f"Intraday setups config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Intraday setups YAML config must be a mapping.")
    return IntradaySetupsConfig(**raw)
