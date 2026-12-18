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


def _sma_seeded_recursive(series: pd.Series, period: int, alpha: float) -> pd.Series:
    """Causal SMA-seeded recursive moving average (exact TA-Lib / Wilder convention)."""
    vals = series.to_numpy(dtype=float)
    n = len(vals)
    out = np.full(n, np.nan, dtype=float)
    if period <= 0 or n < period:
        return pd.Series(out, index=series.index, dtype="float64")

    # Find first contiguous window of `period` finite values
    valid = np.isfinite(vals)
    seed_idx = -1
    run = 0
    for i in range(n):
        run = run + 1 if valid[i] else 0
        if run == period:
            seed_idx = i
            break

    if seed_idx == -1:
        return pd.Series(out, index=series.index, dtype="float64")

    out[seed_idx] = float(np.mean(vals[seed_idx - period + 1 : seed_idx + 1]))
    for i in range(seed_idx + 1, n):
        if valid[i]:
            out[i] = alpha * vals[i] + (1.0 - alpha) * out[i - 1]
        else:
            out[i] = out[i - 1]
    return pd.Series(out, index=series.index, dtype="float64")


def ema_series(series: pd.Series, period: int) -> pd.Series:
    """Causal SMA-seeded Exponential Moving Average (alpha = 2 / (period + 1))."""
    return _sma_seeded_recursive(series, period, alpha=2.0 / (period + 1.0))


def wilder_rma(series: pd.Series, period: int) -> pd.Series:
    """Causal SMA-seeded Wilder's Moving Average (alpha = 1 / period)."""
    return _sma_seeded_recursive(series, period, alpha=1.0 / float(period))


IndicatorFunc = Callable[[pd.DataFrame, dict[str, Any]], IndicatorResult]
