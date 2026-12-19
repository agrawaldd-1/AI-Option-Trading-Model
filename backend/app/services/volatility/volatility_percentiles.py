import math
from typing import Sequence


def rolling_percentile_rank(history: Sequence[float], current_value: float, lookback: int, min_obs: int = 20) -> float | None:
    """
    Strictly past-only percentile rank in [0, 100]:
    percentage of past observations in trailing `lookback` window strictly below `current_value`.
    Returns None if fewer than `min_obs` valid observations exist.
    """
    valid = [v for v in history[-lookback:] if v is not None and math.isfinite(v)]
    if len(valid) < min_obs or not math.isfinite(current_value):
        return None
    below = sum(1 for v in valid if v < current_value)
    return round((below / len(valid)) * 100.0, 4)


def rolling_zscore(history: Sequence[float], current_value: float, window: int, min_obs: int = 5) -> tuple[float | None, float | None]:
    """
    Compute (rolling_std, zscore) over trailing `window` observations.
    Returns (0.0, None) when variance is zero (constant-value window) to prevent division by zero.
    """
    valid = [v for v in history[-window:] if v is not None and math.isfinite(v)]
    if len(valid) < min_obs or not math.isfinite(current_value):
        return None, None
    mean = sum(valid) / len(valid)
    var = sum((v - mean) ** 2 for v in valid) / len(valid)
    std = math.sqrt(max(0.0, var))
    if std <= 1e-12:
        return 0.0, None
    return round(std, 6), round((current_value - mean) / std, 6)
