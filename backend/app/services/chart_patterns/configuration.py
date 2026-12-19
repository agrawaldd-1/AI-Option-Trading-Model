import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class ChartSourceVersionsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    features: str = "1.0.1"
    candlestick_patterns: str = "1.0.0"
    market_structure: str = "1.0.1"


class ChartPatternRuleConfig(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool = True
    category: Literal["REVERSAL", "CONTINUATION", "ADVANCED"]
    direction_hypothesis: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    supported_timeframes: list[str] = Field(default_factory=lambda: ["15m", "1h", "1d"])
    min_swings: int = Field(ge=2, le=12)
    min_duration_bars: int = Field(ge=4, le=100)
    max_duration_bars: int = Field(ge=10, le=500)
    min_pattern_height_atr: float | None = Field(default=None, gt=0.0, le=20.0)
    breakout_buffer_atr: float = Field(ge=0.0, le=5.0)
    confirmation_window: int = Field(ge=1, le=50)
    retest_window: int = Field(ge=1, le=30)
    max_formation_age_bars: int = Field(ge=10, le=500)

    peak_equality_tolerance_pct: float | None = Field(default=None, gt=0.0, le=0.2)
    shoulder_tolerance_pct: float | None = Field(default=None, gt=0.0, le=0.2)
    min_head_prominence_atr: float | None = Field(default=None, gt=0.0, le=10.0)
    min_trendline_touches: int | None = Field(default=None, ge=2, le=10)
    max_residual_atr: float | None = Field(default=None, gt=0.0, le=5.0)
    min_convergence_ratio: float | None = Field(default=None, gt=0.0, le=1.0)
    max_curve_residual_atr: float | None = Field(default=None, gt=0.0, le=5.0)
    min_impulse_atr: float | None = Field(default=None, gt=0.0, le=20.0)
    max_retracement_ratio: float | None = Field(default=None, gt=0.0, le=1.0)
    horizontal_tolerance_pct: float | None = Field(default=None, gt=0.0, le=0.2)
    max_handle_retracement_ratio: float | None = Field(default=None, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def check_durations(self) -> "ChartPatternRuleConfig":
        if self.max_duration_bars <= self.min_duration_bars:
            raise ValueError("max_duration_bars must exceed min_duration_bars")
        return self


class ChartPatternsConfig(BaseModel):
    model_config = {"extra": "forbid"}

    version: str = "1.0.0"
    source_versions: ChartSourceVersionsConfig = Field(default_factory=ChartSourceVersionsConfig)
    supported_timeframes: list[str] = Field(default_factory=lambda: ["5m", "15m", "1h", "1d"])
    primary_timeframes: list[str] = Field(default_factory=lambda: ["15m", "1h"])
    session_boundary_policy: Literal["strict_same_session", "allow_multi_session_with_age_cap"] = (
        "allow_multi_session_with_age_cap"
    )
    deduplication_policy: Literal["stable_anchor_uid"] = "stable_anchor_uid"
    max_context_staleness_seconds: dict[str, int] = Field(
        default_factory=lambda: {"5m": 600, "15m": 1800, "1h": 7200, "1d": 172800}
    )
    patterns: dict[str, ChartPatternRuleConfig]

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _default_chart_config_path() -> Path:
    container_path = Path("/configs/chart_patterns.yaml")
    if container_path.exists():
        return container_path
    return Path(__file__).resolve().parents[4] / "configs" / "chart_patterns.yaml"


def load_chart_patterns_config(path: Path | None = None) -> ChartPatternsConfig:
    cfg_path = path or _default_chart_config_path()
    if not cfg_path.exists():
        raise FileNotFoundError(f"Chart patterns config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Chart patterns YAML config must be a mapping.")
    return ChartPatternsConfig(**raw)
