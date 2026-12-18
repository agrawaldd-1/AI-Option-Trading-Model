import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator


class PatternRuleConfig(BaseModel):
    enabled: bool = True
    direction: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    required_candles: int = Field(ge=1, le=5)
    confirmation_window: int = Field(default=3, ge=1, le=20)
    model_config = {"extra": "allow"}

    @field_validator("*", mode="before")
    @classmethod
    def validate_ratios(cls, v: Any, info: Any) -> Any:
        name = info.field_name or ""
        if isinstance(v, (int, float)) and ("ratio" in name or "to_range" in name or "tolerance" in name):
            if v < 0.0 or v > 1.0:
                raise ValueError(f"{name} must be in [0.0, 1.0], got {v}")
        return v


class CandlestickConfig(BaseModel):
    version: str = "1.0.0"
    feature_version: str = "1.0.1"
    supported_timeframes: list[str] = Field(default_factory=lambda: ["5m", "15m", "1h", "1d"])
    gap_policy: Literal["strict_gap", "intraday_relaxed"] = "intraday_relaxed"
    session_boundary_policy: Literal["strict_same_session", "allow_cross_session"] = "strict_same_session"
    prior_trend_lookback: int = Field(default=5, ge=2, le=50)
    confirmation_window: int = Field(default=3, ge=1, le=20)
    same_candle_conflict_policy: Literal["INVALIDATED", "CONFIRMED"] = "INVALIDATED"
    relative_body_lookback: int = Field(default=14, ge=3, le=100)
    patterns: dict[str, PatternRuleConfig]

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
