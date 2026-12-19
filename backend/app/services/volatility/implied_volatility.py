import math
from typing import Sequence


def compute_iv_percentile_and_rank(
    comparable_iv_history: Sequence[float],
    current_iv: float | None,
    lookback: int = 252,
    min_obs: int = 20,
) -> tuple[float | None, float | None]:
    """
    Compute (iv_percentile, iv_rank) over comparable maturity/moneyness historical IV observations.
    - IV Percentile = % of historical observations strictly below current_iv.
    - IV Rank = (current_iv - min_iv) / (max_iv - min_iv), returning None when range == 0.
    """
    if current_iv is None or not math.isfinite(current_iv) or current_iv <= 0:
        return None, None
    valid = [v for v in comparable_iv_history[-lookback:] if v is not None and math.isfinite(v) and v > 0]
    if len(valid) < min_obs:
        return None, None

    below = sum(1 for v in valid if v < current_iv)
    iv_pct = round((below / len(valid)) * 100.0, 4)

    lo = min(valid)
    hi = max(valid)
    if hi - lo <= 1e-9:
        iv_rank = None
    else:
        iv_rank = round(max(0.0, min(1.0, (current_iv - lo) / (hi - lo))) * 100.0, 4)
    return iv_pct, iv_rank
