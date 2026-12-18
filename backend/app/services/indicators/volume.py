from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.services.indicators.base import (
    IndicatorDefinition,
    IndicatorResult,
    safe_divide,
    sma_series,
)
from app.services.indicators.configuration import DEFAULT_VOLUME_CONFIG
from app.services.indicators.registry import REGISTRY
from app.services.indicators.validation import validate_ohlcv_dataframe

IST = ZoneInfo("Asia/Kolkata")

VOLUME_DEFINITION = IndicatorDefinition(
    indicator_id="volume_suite",
    name="Volume Indicators & Session VWAP",
    category="volume",
    input_fields=("high", "low", "close", "volume", "timestamp"),
    default_params=DEFAULT_VOLUME_CONFIG,
    warmup_periods=50,
    supported_timeframes=("1d", "1h", "15m", "5m"),
    output_fields=(
        "vwap", "volume_sma_10", "volume_sma_20", "volume_sma_50",
        "relative_volume", "obv", "volume_roc_10", "mfi_14",
        "volume_zscore_20", "volume_spike",
    ),
    calculation_method="Session-reset VWAP (Asia/Kolkata), OBV, Money Flow Index, Volume Z-Score",
    version="1.0.0",
    requires_volume=True,
    applicability="volume_bearing_instruments_only",
)


def compute_volume_indicators(
    df: pd.DataFrame,
    params: dict[str, Any] | None = None,
) -> IndicatorResult:
    """Compute volume indicators only when genuine traded volume is available."""
    cfg = {**DEFAULT_VOLUME_CONFIG, **(params or {})}
    data = validate_ohlcv_dataframe(df)
    out = pd.DataFrame(index=data.index)

    if data.empty:
        return IndicatorResult(
            indicator_id=VOLUME_DEFINITION.indicator_id,
            version=VOLUME_DEFINITION.version,
            data=out,
        )

    high = data["high"]
    low = data["low"]
    close = data["close"]
    vol_raw = data["volume"]
    missing_vol_mask = vol_raw.isna()
    vol = vol_raw.fillna(0.0)
    # Strictly causal cumulative volume check: no future-bar look-ahead; missing volume != zero volume
    causal_has_vol = (~missing_vol_mask) & (vol.cumsum() > 0)
    tp = (high + low + close) / 3.0

    # Session VWAP (reset at NSE Asia/Kolkata trading date)
    if "timestamp" in data.columns:
        ts_ist = pd.to_datetime(data["timestamp"], utc=True).dt.tz_convert(IST)
        session_dates = ts_ist.dt.date
        pv = tp * vol
        cum_pv = pv.groupby(session_dates).cumsum()
        cum_vol = vol.groupby(session_dates).cumsum()
        out["vwap"] = safe_divide(cum_pv, cum_vol)
    else:
        out["vwap"] = np.nan

    for p in cfg["volume_sma_periods"]:
        out[f"volume_sma_{p}"] = sma_series(vol, p)

    out["relative_volume"] = safe_divide(vol, out.get("volume_sma_20", sma_series(vol, 20)))

    # OBV
    direction = np.sign(close.diff()).fillna(0.0)
    out["obv"] = (direction * vol).cumsum()

    # Volume ROC
    vroc_p = int(cfg["volume_roc_period"])
    out[f"volume_roc_{vroc_p}"] = safe_divide(vol - vol.shift(vroc_p), vol.shift(vroc_p)) * 100.0

    # Money Flow Index (14)
    mfi_p = int(cfg["mfi_period"])
    raw_mf = tp * vol
    tp_diff = tp.diff()
    pos_mf = pd.Series(np.where(tp_diff > 0, raw_mf, 0.0), index=out.index)
    neg_mf = pd.Series(np.where(tp_diff < 0, raw_mf, 0.0), index=out.index)
    pos_sum = pos_mf.rolling(window=mfi_p, min_periods=mfi_p).sum()
    neg_sum = neg_mf.rolling(window=mfi_p, min_periods=mfi_p).sum()
    mfr = safe_divide(pos_sum, neg_sum)
    mfi = np.where(
        pos_sum.isna() | neg_sum.isna(),
        np.nan,
        np.where((pos_sum == 0) & (neg_sum == 0), 50.0, np.where(neg_sum == 0, 100.0, 100.0 - (100.0 / (1.0 + mfr)))),
    )
    out[f"mfi_{mfi_p}"] = pd.Series(mfi, index=out.index, dtype="float64")

    # Volume Z-Score & Spike
    z_p = int(cfg["volume_zscore_period"])
    v_mean = sma_series(vol, z_p)
    v_std = vol.rolling(window=z_p, min_periods=z_p).std(ddof=0)
    out[f"volume_zscore_{z_p}"] = safe_divide(vol - v_mean, v_std)
    out["volume_spike"] = np.where(
        out[f"volume_zscore_{z_p}"].notna(),
        out[f"volume_zscore_{z_p}"] >= float(cfg["volume_spike_zscore"]),
        np.nan,
    )

    # Mask all rows where causal cumulative volume is 0 (no genuine traded volume up to bar i)
    for col in out.columns:
        out[col] = np.where(causal_has_vol, out[col], np.nan)

    availability = {col: bool(out[col].notna().any()) for col in out.columns}
    unavailable_reasons = (
        {
            "volume_suite": "Genuine traded volume is unavailable (all zero or null); spot index volume is never fabricated."
        }
        if not bool(causal_has_vol.any())
        else {}
    )
    return IndicatorResult(
        indicator_id=VOLUME_DEFINITION.indicator_id,
        version=VOLUME_DEFINITION.version,
        data=out,
        availability=availability,
        unavailable_reasons=unavailable_reasons,
    )


REGISTRY.register(VOLUME_DEFINITION, compute_volume_indicators)
