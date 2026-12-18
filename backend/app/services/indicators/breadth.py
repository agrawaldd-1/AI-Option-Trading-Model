from typing import Any

import numpy as np
import pandas as pd

from app.services.indicators.base import ema_series, safe_divide, sma_series


def compute_available_universe_breadth(
    stock_closes: pd.DataFrame,
    total_universe_count: int | None = None,
) -> pd.DataFrame:
    """
    Compute point-in-time market breadth from a wide DataFrame of stock closes
    (index=UTC timestamp, columns=stock symbols).

    Note: Explicitly labeled as available-stock-universe breadth because
    point-in-time historical NIFTY 50 constituent membership is not assumed.
    """
    if stock_closes.empty:
        return pd.DataFrame()

    df = stock_closes.sort_index().astype(float)
    prev_close = df.shift(1)
    returns = safe_divide_df(df - prev_close, prev_close)

    advances = (returns > 0).sum(axis=1)
    declines = (returns < 0).sum(axis=1)
    unchanged = (returns == 0).sum(axis=1)
    active_count = returns.notna().sum(axis=1)

    # Moving average breadth
    ema20 = df.apply(lambda s: ema_series(s, 20))
    sma50 = df.apply(lambda s: sma_series(s, 50))
    sma200 = df.apply(lambda s: sma_series(s, 200))

    valid_ema20 = ema20.notna().sum(axis=1)
    valid_sma50 = sma50.notna().sum(axis=1)
    valid_sma200 = sma200.notna().sum(axis=1)

    out = pd.DataFrame(index=df.index)
    out["advance_count"] = advances.astype(int)
    out["decline_count"] = declines.astype(int)
    out["unchanged_count"] = unchanged.astype(int)
    out["advance_decline_ratio"] = safe_divide(
        advances.astype(float), declines.astype(float)
    )
    out["pct_above_ema_20"] = safe_divide(
        (df > ema20).sum(axis=1).astype(float), valid_ema20.astype(float)
    ) * 100.0
    out["pct_above_sma_50"] = safe_divide(
        (df > sma50).sum(axis=1).astype(float), valid_sma50.astype(float)
    ) * 100.0
    out["pct_above_sma_200"] = safe_divide(
        (df > sma200).sum(axis=1).astype(float), valid_sma200.astype(float)
    ) * 100.0
    out["constituent_return_dispersion"] = returns.std(axis=1, ddof=0) * 100.0

    denom = float(total_universe_count or df.shape[1])
    out["breadth_coverage_ratio"] = (active_count.astype(float) / denom) if denom > 0 else np.nan
    out["breadth_label"] = "available_stock_universe_breadth"
    return out


def safe_divide_df(num: pd.DataFrame, den: pd.DataFrame) -> pd.DataFrame:
    with np.errstate(divide="ignore", invalid="ignore"):
        arr = np.where((den.values == 0.0) | ~np.isfinite(den.values) | ~np.isfinite(num.values), np.nan, num.values / den.values)
    return pd.DataFrame(arr, index=num.index, columns=num.columns, dtype="float64")


def compute_sector_relative_strength(
    sector_closes: pd.DataFrame,
    nifty_close: pd.Series,
    lookback: int = 1,
) -> pd.DataFrame:
    """Compute sector returns and relative strength vs NIFTY over lookback bars."""
    if sector_closes.empty or nifty_close.empty:
        return pd.DataFrame()

    aligned_nifty = nifty_close.reindex(sector_closes.index).astype(float)
    nifty_ret = safe_divide(aligned_nifty - aligned_nifty.shift(lookback), aligned_nifty.shift(lookback)) * 100.0

    out = pd.DataFrame(index=sector_closes.index)
    for col in sector_closes.columns:
        s = sector_closes[col].astype(float)
        sec_ret = safe_divide(s - s.shift(lookback), s.shift(lookback)) * 100.0
        clean_name = col.replace("NSE:", "").lower()
        out[f"{clean_name}_ret_{lookback}"] = sec_ret
        out[f"{clean_name}_rs_vs_nifty"] = sec_ret - nifty_ret
    return out
