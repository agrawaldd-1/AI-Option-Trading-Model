from datetime import date
from typing import Any

import pandas as pd

from app.services.features.alignment import compute_available_at
from app.services.indicators.contextual import compute_contextual_features
from app.services.indicators.market_structure import compute_market_structure
from app.services.indicators.momentum import compute_momentum_indicators
from app.services.indicators.price_levels import compute_price_levels
from app.services.indicators.trend import compute_trend_indicators
from app.services.indicators.volatility import compute_volatility_indicators
from app.services.indicators.volume import compute_volume_indicators


def compute_all_indicators_for_frame(
    df: pd.DataFrame,
    timeframe: str,
    expiry_dates: set[date] | None = None,
    contract_expiry: date | None = None,
    lower_tf_df: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """
    Run all Phase 4 indicator families on a single instrument/timeframe DataFrame.
    Returns (features_df, unavailable_families).
    """
    if df.empty:
        return pd.DataFrame(), []

    base = df.sort_values("timestamp").reset_index(drop=True)
    source_versions = base["source_version"] if "source_version" in base.columns else None
    avail_at = compute_available_at(base["timestamp"], timeframe, source_versions)

    trend_res = compute_trend_indicators(base)
    mom_res = compute_momentum_indicators(base)
    vol_res = compute_volatility_indicators(base, params={"timeframe": timeframe})
    volm_res = compute_volume_indicators(base)
    struct_res = compute_market_structure(base)
    levels_res = compute_price_levels(base, params={"timeframe": timeframe, "lower_tf_df": lower_tf_df})
    ctx_res = compute_contextual_features(
        base,
        params={"expiry_dates": expiry_dates or set(), "contract_expiry": contract_expiry},
    )

    unavailable: list[str] = []
    if volm_res.unavailable_reasons:
        unavailable.append("volume_suite")

    meta_cols = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(base["timestamp"], utc=True),
            "candle_close_time": avail_at,
            "available_at": avail_at,
            "quality_status": base["quality_status"] if "quality_status" in base.columns else "VALID",
            "source_version": base["source_version"] if "source_version" in base.columns else "v1",
        },
        index=base.index,
    )

    combined = pd.concat(
        [
            meta_cols,
            trend_res.data,
            mom_res.data,
            vol_res.data,
            volm_res.data,
            struct_res.data,
            levels_res.data,
            ctx_res.data,
        ],
        axis=1,
    )
    return combined, unavailable
