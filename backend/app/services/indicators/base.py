from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class IndicatorDefinition:
    """Metadata and calculation contract for a deterministic technical indicator."""

    indicator_id: str
    name: str
    category: str  # trend, momentum, volatility, volume, structure, levels, breadth, contextual
    input_fields: tuple[str, ...]
    default_params: dict[str, Any]
    warmup_periods: int
    supported_timeframes: tuple[str, ...]
    output_fields: tuple[str, ...]
    calculation_method: str
    version: str = "1.0.0"
    requires_volume: bool = False
    missing_data_policy: str = "preserve_nan_no_bfill"
    applicability: str = "all_instruments"


@dataclass
class IndicatorResult:
    """Standardized output from an indicator family computation."""

    indicator_id: str
    version: str
    data: pd.DataFrame
    availability: dict[str, bool] = field(default_factory=dict)
    unavailable_reasons: dict[str, str] = field(default_factory=dict)


def safe_divide(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Vectorized division returning NaN on zero or non-finite denominators."""
    num = pd.to_numeric(numerator, errors="coerce").astype(float)
    den = pd.to_numeric(denominator, errors="coerce").astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        res = np.where((den == 0.0) | ~np.isfinite(den) | ~np.isfinite(num), np.nan, num / den)
    return pd.Series(res, index=numerator.index, dtype="float64")


def sma_series(series: pd.Series, period: int) -> pd.Series:
    """Causal Simple Moving Average."""
    return series.astype(float).rolling(window=period, min_periods=period).mean()


def ema_series(series: pd.Series, period: int) -> pd.Series:
    """Causal SMA-seeded Exponential Moving Average."""
    s = series.astype(float)
    return s.ewm(span=period, adjust=False, min_periods=period).mean()


def wilder_rma(series: pd.Series, period: int) -> pd.Series:
    """Causal Wilder's Moving Average (alpha = 1/period, SMA-seeded)."""
    s = series.astype(float)
    return s.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


IndicatorFunc = Callable[[pd.DataFrame, dict[str, Any]], IndicatorResult]
