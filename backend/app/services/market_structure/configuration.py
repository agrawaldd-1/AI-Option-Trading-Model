import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class SourceVersionsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    features: str = "1.0.1"
    candlestick_patterns: str = "1.0.0"


class SwingsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    left_bars: int = Field(default=2, ge=1, le=10)
    right_bars: int = Field(default=2, ge=1, le=10)
    equal_tolerance_pct: float = Field(default=0.001, ge=0.0, le=0.05)
    equal_tolerance_atr: float = Field(default=0.15, ge=0.0, le=2.0)
    min_separation_bars: int = Field(default=2, ge=1, le=20)
    min_prominence_atr: float = Field(default=0.25, ge=0.0, le=5.0)
    session_boundary_policy: Literal["strict_same_session", "allow_cross_session"] = "strict_same_session"
    tie_policy: Literal["strict_first", "strict_last"] = "strict_first"


class StructureBreakConfig(BaseModel):
    model_config = {"extra": "forbid"}
    confirmation: Literal["candle_close"] = "candle_close"
    min_break_atr: float = Field(default=0.10, ge=0.0, le=2.0)
    min_break_pct: float = Field(default=0.0005, ge=0.0, le=0.05)


class LiquiditySweepConfig(BaseModel):
    model_config = {"extra": "forbid"}
    min_breach_atr: float = Field(default=0.05, ge=0.0, le=2.0)
    require_close_back_inside: bool = True
    multi_candle_window: int = Field(default=3, ge=2, le=10)
    equal_cluster_min_touches: int = Field(default=2, ge=2, le=10)


class SupplyDemandConfig(BaseModel):
    model_config = {"extra": "forbid"}
    max_base_candles: int = Field(default=4, ge=1, le=10)
    max_base_body_ratio: float = Field(default=0.50, gt=0.0, le=1.0)
    min_displacement_atr: float = Field(default=1.50, gt=0.0, le=10.0)
    zone_convention: Literal["body_to_wick", "full_range", "body_only"] = "body_to_wick"
    max_age_bars: int = Field(default=200, ge=10, le=2000)


class OrderBlockConfig(BaseModel):
    model_config = {"extra": "forbid"}
    max_origin_lookback: int = Field(default=5, ge=1, le=20)
    min_displacement_atr: float = Field(default=1.50, gt=0.0, le=10.0)
    require_bos: bool = True
    zone_convention: Literal["full_range", "body_only"] = "full_range"
    max_age_bars: int = Field(default=200, ge=10, le=2000)


class FairValueGapConfig(BaseModel):
    model_config = {"extra": "forbid"}
    min_gap_atr: float = Field(default=0.10, ge=0.0, le=5.0)
    require_consecutive_candles: bool = True
    max_age_bars: int = Field(default=200, ge=10, le=2000)


class PremiumDiscountConfig(BaseModel):
    model_config = {"extra": "forbid"}
    equilibrium_tolerance_pct: float = Field(default=0.05, ge=0.0, le=0.25)


class InducementConfig(BaseModel):
    model_config = {"extra": "forbid"}
    min_reclaim_bars: int = Field(default=3, ge=1, le=15)


class RejectionBlockConfig(BaseModel):
    model_config = {"extra": "forbid"}
    min_rejection_wick_ratio: float = Field(default=0.45, gt=0.0, le=1.0)
    zone_convention: Literal["wick_range", "full_range"] = "wick_range"
    max_age_bars: int = Field(default=150, ge=10, le=2000)


class MarketStructureConfig(BaseModel):
    model_config = {"extra": "forbid"}

    version: str = "1.0.0"
    supported_timeframes: list[str] = Field(default_factory=lambda: ["5m", "15m", "1h", "1d"])
    source_versions: SourceVersionsConfig = Field(default_factory=SourceVersionsConfig)
    context_staleness_seconds: dict[str, int] = Field(
        default_factory=lambda: {"5m": 600, "15m": 1800, "1h": 7200, "1d": 172800}
    )
    swings: SwingsConfig = Field(default_factory=SwingsConfig)
    structure_break: StructureBreakConfig = Field(default_factory=StructureBreakConfig)
    liquidity_sweep: LiquiditySweepConfig = Field(default_factory=LiquiditySweepConfig)
    supply_demand: SupplyDemandConfig = Field(default_factory=SupplyDemandConfig)
    order_block: OrderBlockConfig = Field(default_factory=OrderBlockConfig)
    fair_value_gap: FairValueGapConfig = Field(default_factory=FairValueGapConfig)
    premium_discount: PremiumDiscountConfig = Field(default_factory=PremiumDiscountConfig)
    inducement: InducementConfig = Field(default_factory=InducementConfig)
    rejection_block: RejectionBlockConfig = Field(default_factory=RejectionBlockConfig)

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _default_ms_config_path() -> Path:
    container_path = Path("/configs/market_structure.yaml")
    if container_path.exists():
        return container_path
    return Path(__file__).resolve().parents[4] / "configs" / "market_structure.yaml"


def load_market_structure_config(path: Path | None = None) -> MarketStructureConfig:
    cfg_path = path or _default_ms_config_path()
    if not cfg_path.exists():
        raise FileNotFoundError(f"Market structure config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Market structure YAML config must be a mapping.")
    return MarketStructureConfig(**raw)
