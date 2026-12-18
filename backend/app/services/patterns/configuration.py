import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

import app.services.patterns.candlestick  # noqa: F401
from app.services.patterns.registry import PATTERN_REGISTRY


class ContextThresholdsConfig(BaseModel):
    model_config = {"extra": "forbid"}

    neutral_adx_max: float = Field(default=20.0, gt=0.0, le=100.0)
    bullish_rsi_oversold_max: float = Field(default=40.0, ge=0.0, le=100.0)
    bullish_rsi_overbought_min: float = Field(default=75.0, ge=0.0, le=100.0)
    bearish_rsi_overbought_min: float = Field(default=60.0, ge=0.0, le=100.0)
    bearish_rsi_oversold_max: float = Field(default=25.0, ge=0.0, le=100.0)
    level_proximity_pct: float = Field(default=0.003, gt=0.0, le=0.1)
    max_feature_staleness_seconds: dict[str, int] = Field(
        default_factory=lambda: {"5m": 600, "15m": 1800, "1h": 7200, "1d": 172800}
    )


class PatternRuleConfig(BaseModel):
    model_config = {"extra": "forbid"}

    enabled: bool = True
    direction: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    required_candles: int = Field(ge=1, le=5)
    confirmation_window: int = Field(default=3, ge=1, le=20)

    # Strict pattern-specific optional parameters
    max_body_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    min_body_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    max_upper_wick_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    max_lower_wick_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    min_upper_wick_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    min_lower_wick_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    min_lower_wick_to_body: float | None = Field(default=None, gt=0.0, le=20.0)
    min_upper_wick_to_body: float | None = Field(default=None, gt=0.0, le=20.0)
    min_relative_body: float | None = Field(default=None, gt=0.0, le=20.0)
    engulf_tolerance: float | None = Field(default=None, ge=0.0, le=1.0)
    min_first_body_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    max_star_body_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    min_recovery_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    min_decline_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    min_penetration_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    low_tolerance_pct: float | None = Field(default=None, ge=0.0, le=1.0)
    high_tolerance_pct: float | None = Field(default=None, ge=0.0, le=1.0)
    min_second_close_location: float | None = Field(default=None, ge=0.0, le=1.0)
    max_second_close_location: float | None = Field(default=None, ge=0.0, le=1.0)
    max_second_to_first_body: float | None = Field(default=None, ge=0.0, le=1.0)
    max_doji_body_to_range: float | None = Field(default=None, ge=0.0, le=1.0)
    require_prior_downtrend: bool | None = None
    require_prior_uptrend: bool | None = None


REQUIRED_PATTERN_PARAMS: dict[str, tuple[str, ...]] = {
    "HAMMER": ("max_body_to_range", "min_lower_wick_to_body", "max_upper_wick_to_range"),
    "BULLISH_ENGULFING": ("engulf_tolerance", "min_body_to_range"),
    "MORNING_STAR": ("min_first_body_to_range", "max_star_body_to_range", "min_recovery_ratio"),
    "THREE_WHITE_SOLDIERS": ("min_body_to_range", "max_upper_wick_to_range"),
    "PIERCING_LINE": ("min_first_body_to_range", "min_penetration_ratio"),
    "BULLISH_MARUBOZU": ("min_body_to_range", "max_upper_wick_to_range", "max_lower_wick_to_range", "min_relative_body"),
    "TWEEZER_BOTTOM": ("low_tolerance_pct", "min_second_close_location"),
    "BULLISH_HARAMI": ("min_first_body_to_range", "max_second_to_first_body"),
    "SHOOTING_STAR": ("max_body_to_range", "min_upper_wick_to_body", "max_lower_wick_to_range"),
    "BEARISH_ENGULFING": ("engulf_tolerance", "min_body_to_range"),
    "EVENING_STAR": ("min_first_body_to_range", "max_star_body_to_range", "min_decline_ratio"),
    "THREE_BLACK_CROWS": ("min_body_to_range", "max_lower_wick_to_range"),
    "DARK_CLOUD_COVER": ("min_first_body_to_range", "min_penetration_ratio"),
    "BEARISH_MARUBOZU": ("min_body_to_range", "max_upper_wick_to_range", "max_lower_wick_to_range", "min_relative_body"),
    "TWEEZER_TOP": ("high_tolerance_pct", "max_second_close_location"),
    "BEARISH_HARAMI": ("min_first_body_to_range", "max_second_to_first_body"),
    "DOJI": ("max_body_to_range",),
    "DRAGONFLY_DOJI": ("max_body_to_range", "min_lower_wick_to_range", "max_upper_wick_to_range"),
    "GRAVESTONE_DOJI": ("max_body_to_range", "min_upper_wick_to_range", "max_lower_wick_to_range"),
    "SPINNING_TOP": ("min_body_to_range", "max_body_to_range", "min_upper_wick_to_range", "min_lower_wick_to_range"),
    "INSIDE_BAR": (),
    "OUTSIDE_BAR": (),
    "HARAMI_CROSS": ("min_first_body_to_range", "max_doji_body_to_range"),
}


class CandlestickConfig(BaseModel):
    model_config = {"extra": "forbid"}

    version: str = "1.0.0"
    feature_version: str = "1.0.1"
    supported_timeframes: list[str] = Field(default_factory=lambda: ["5m", "15m", "1h", "1d"])
    gap_policy: Literal["strict_gap", "intraday_relaxed"] = "intraday_relaxed"
    session_boundary_policy: Literal["strict_same_session", "allow_cross_session"] = "strict_same_session"
    confirmation_session_policy: Literal["strict_same_session", "allow_cross_session"] = "strict_same_session"
    missing_interval_policy: Literal["expire_on_gap", "count_elapsed_bars"] = "expire_on_gap"
    prior_trend_lookback: int = Field(default=5, ge=2, le=50)
    confirmation_window: int = Field(default=3, ge=1, le=20)
    same_candle_conflict_policy: Literal["INVALIDATED", "CONFIRMED"] = "INVALIDATED"
    relative_body_lookback: int = Field(default=14, ge=3, le=100)
    context_thresholds: ContextThresholdsConfig = Field(default_factory=ContextThresholdsConfig)
    patterns: dict[str, PatternRuleConfig]

    @model_validator(mode="after")
    def validate_patterns_against_registry(self) -> "CandlestickConfig":
        for pat_name, pat_cfg in self.patterns.items():
            try:
                defn = PATTERN_REGISTRY.get_definition(pat_name)
            except KeyError as exc:
                raise ValueError(f"Unknown pattern in configuration: {pat_name}") from exc
            if pat_cfg.direction != defn.direction:
                raise ValueError(
                    f"Pattern {pat_name} direction mismatch: config={pat_cfg.direction}, registry={defn.direction}"
                )
            if pat_cfg.required_candles != defn.required_candles:
                raise ValueError(
                    f"Pattern {pat_name} required_candles mismatch: config={pat_cfg.required_candles}, registry={defn.required_candles}"
                )
            for req_field in REQUIRED_PATTERN_PARAMS.get(pat_name, ()):
                if getattr(pat_cfg, req_field, None) is None:
                    raise ValueError(
                        f"Pattern {pat_name} is missing required configuration parameter: {req_field}"
                    )
        return self

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _default_config_path() -> Path:
    container_path = Path("/configs/patterns/candlestick.yaml")
    if container_path.exists():
        return container_path
    # Local repo fallback relative to backend/app/services/patterns/configuration.py
    return Path(__file__).resolve().parents[4] / "configs" / "patterns" / "candlestick.yaml"


def load_candlestick_config(path: Path | None = None) -> CandlestickConfig:
    cfg_path = path or _default_config_path()
    if not cfg_path.exists():
        raise FileNotFoundError(f"Candlestick config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Candlestick YAML config must be a mapping.")
    return CandlestickConfig(**raw)
