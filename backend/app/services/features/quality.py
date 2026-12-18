from typing import Any

import numpy as np
import pandas as pd


def evaluate_feature_quality(
    features_df: pd.DataFrame,
    unavailable_groups: list[str],
    warmup_rows: int = 200,
) -> dict[str, Any]:
    """Audit computed feature DataFrame for infinities, unexpected NaNs, and warm-up bounds."""
    if features_df.empty:
        return {
            "total_rows": 0,
            "warmup_nan_rows": 0,
            "unexpected_nan_count": 0,
            "inf_count": 0,
            "unavailable_feature_groups": unavailable_groups,
        }

    numeric_df = features_df.select_dtypes(include=[np.number])
    inf_count = int(np.isinf(numeric_df.to_numpy(dtype=float)).sum())

    # Exclude columns belonging to explicitly unavailable groups (e.g., volume_suite on spot index)
    vol_cols = {
        "vwap", "volume_sma_10", "volume_sma_20", "volume_sma_50",
        "relative_volume", "obv", "volume_roc_10", "mfi_14",
        "volume_zscore_20", "volume_spike",
    }
    check_cols = [
        c for c in numeric_df.columns
        if not ("volume_suite" in unavailable_groups and c in vol_cols)
        and c not in ("days_to_expiry", "is_expiry_day", "confirmed_swing_high", "confirmed_swing_low", "orh_15", "orl_15", "orh_30", "orl_30")
    ]

    post_warmup = numeric_df[check_cols].iloc[warmup_rows:] if len(numeric_df) > warmup_rows else pd.DataFrame()
    unexpected_nans = int(post_warmup.isna().sum().sum()) if not post_warmup.empty else 0

    return {
        "total_rows": len(features_df),
        "warmup_nan_rows": min(warmup_rows, len(features_df)),
        "unexpected_nan_count": unexpected_nans,
        "inf_count": inf_count,
        "unavailable_feature_groups": unavailable_groups,
    }
