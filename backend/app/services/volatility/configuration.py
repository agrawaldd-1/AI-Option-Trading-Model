import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator


class VolSourceVersionsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    features: str = "1.0.1"
    options_analysis: str = "1.0.1"


class AnnualizationConfig(BaseModel):
    model_config = {"extra": "forbid"}
    trading_days_per_year: float = Field(gt=0.0, le=366.0)
    intraday_bars_per_day: dict[str, float]


class VolWindowsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    rv_windows: list[int] = Field(min_length=1)
    primary_rv_window: int = Field(ge=2, le=252)
    vix_ma_windows: list[int] = Field(min_length=1)
    vix_zscore_window: int = Field(ge=5, le=252)
    percentile_lookback: int = Field(ge=20, le=2000)
    min_warmup_observations: int = Field(ge=5, le=500)
    correlation_window: int = Field(ge=5, le=252)

    @model_validator(mode="after")
    def validate_primary(self) -> "VolWindowsConfig":
        if self.primary_rv_window not in self.rv_windows:
            raise ValueError("primary_rv_window must be included in rv_windows.")
        return self


class VolStalenessConfig(BaseModel):
    model_config = {"extra": "forbid"}
    max_vix_age_seconds: dict[str, int]
    max_eod_iv_lagged_sessions: int = Field(ge=0, le=10)


class IvRvConfig(BaseModel):
    model_config = {"extra": "forbid"}
    relatively_low_ratio: float = Field(gt=0.0, lt=2.0)
    relatively_high_ratio: float = Field(gt=0.5, lt=5.0)

    @model_validator(mode="after")
    def validate_order(self) -> "IvRvConfig":
        if self.relatively_high_ratio <= self.relatively_low_ratio:
            raise ValueError("relatively_high_ratio must exceed relatively_low_ratio.")
        return self


class RegimeThresholdsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    low_percentile: float = Field(gt=0.0, lt=50.0)
    high_percentile: float = Field(gt=50.0, lt=100.0)
    extreme_percentile: float = Field(gt=50.0, le=100.0)
    expansion_ratio_threshold: float = Field(gt=1.0, le=5.0)
    contraction_ratio_threshold: float = Field(gt=0.1, lt=1.0)
    vix_trend_threshold: float = Field(default=0.02, gt=0.0, le=0.5)
    vix_expansion_threshold: float = Field(default=1.05, gt=1.0, le=3.0)
    percentile_divergence_threshold: float = Field(default=45.0, gt=5.0, le=100.0)

    @model_validator(mode="after")
    def validate_pcts(self) -> "RegimeThresholdsConfig":
        if self.extreme_percentile <= self.high_percentile:
            raise ValueError("extreme_percentile must exceed high_percentile.")
        return self


class VolatilityConfig(BaseModel):
    model_config = {"extra": "forbid"}
    version: str = "1.0.0"
    underlying: str = "NIFTY"
    source_versions: VolSourceVersionsConfig = Field(default_factory=VolSourceVersionsConfig)
    supported_timeframes: list[str] = Field(default_factory=lambda: ["1d", "1h", "15m", "5m"])
    annualization: AnnualizationConfig
    windows: VolWindowsConfig
    staleness: VolStalenessConfig
    iv_rv: IvRvConfig
    regime_thresholds: RegimeThresholdsConfig

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _resolve_cfg_path(filename: str) -> Path:
    container_path = Path("/configs") / filename
    if container_path.exists():
        return container_path
    return Path(__file__).resolve().parents[4] / "configs" / filename


def load_volatility_config(path: Path | None = None) -> VolatilityConfig:
    cfg_path = path or _resolve_cfg_path("volatility.yaml")
    if not cfg_path.exists():
        raise FileNotFoundError(f"Volatility config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Volatility YAML config must be a mapping.")
    return VolatilityConfig(**raw)
