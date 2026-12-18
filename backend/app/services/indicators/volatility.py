from typing import Any

import numpy as np
import pandas as pd

from app.services.indicators.base import (
    IndicatorDefinition,
    IndicatorResult,
    ema_series,
    safe_divide,
    sma_series,
    wilder_rma,
)
from app.services.indicators.configuration import DEFAULT_VOLATILITY_CONFIG
from app.services.indicators.registry import REGISTRY
from app.services.indicators.validation import validate_ohlcv_dataframe

# NSE regular session: 09:15-15:30 IST (375 mins = 75x 5m, 25x 15m, ~7x 1h buckets)
BARS_PER_YEAR: dict[str, int] = {
    "1d": 252,
    "1h": 252 * 7,
    "15m": 252 * 25,
    "5m": 252 * 75,
}

VOLATILITY_DEFINITION = IndicatorDefinition(
    indicator_id="volatility_suite",
    name="Volatility Indicators Suite",
    category="volatility",
    input_fields=("high", "low", "close"),
    default_params=DEFAULT_VOLATILITY_CONFIG,
    warmup_periods=50,
    supported_timeframes=("1d", "1h", "15m", "5m"),
    output_fields=(
        "atr_14", "atr_pct",
        "bb_upper", "bb_mid", "bb_lower", "bb_bandwidth", "bb_pct_b",
        "kc_upper", "kc_mid", "kc_lower",
        "rolling_std_10", "rolling_std_20", "rolling_std_50",
        "hv_10", "hv_20", "hv_30",
    ),
    calculation_method="Wilder ATR, 20/2 Bollinger Bands, EMA-20/ATR-20x2 Keltner, annualized log-return HV",
    version="1.0.0",
)


def compute_volatility_indicators(
    df: pd.DataFrame,
    params: dict[str, Any] | None = None,
) -> IndicatorResult:
    """Compute causal volatility indicators with timeframe-aware HV annualization."""
    cfg = {**DEFAULT_VOLATILITY_CONFIG, **(params or {})}
    timeframe = str(cfg.get("timeframe", "5m")).lower()
    ann_factor = float(np.sqrt(BARS_PER_YEAR.get(timeframe, 252 * 75)))

    data = validate_ohlcv_dataframe(df)
    out = pd.DataFrame(index=data.index)
    if data.empty:
        return IndicatorResult(indicator_id=VOLATILITY_DEFINITION.indicator_id, version=VOLATILITY_DEFINITION.version, data=out)

    high = data["high"]
    low = data["low"]
    close = data["close"]
    prev_close = close.shift(1)

    tr = pd.concat(
        [(high - low).abs(), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)

    atr_p = int(cfg["atr_period"])
    atr = wilder_rma(tr, atr_p)
    out[f"atr_{atr_p}"] = atr
    out["atr_pct"] = safe_divide(atr, close) * 100.0

    # Bollinger Bands (20, 2)
    bb_p = int(cfg["bb_period"])
    bb_std_mult = float(cfg["bb_std"])
    bb_mid = sma_series(close, bb_p)
    bb_std = close.rolling(window=bb_p, min_periods=bb_p).std(ddof=0)
    bb_upper = bb_mid + bb_std_mult * bb_std
    bb_lower = bb_mid - bb_std_mult * bb_std

    out["bb_mid"] = bb_mid
    out["bb_upper"] = bb_upper
    out["bb_lower"] = bb_lower
    out["bb_bandwidth"] = safe_divide(bb_upper - bb_lower, bb_mid) * 100.0
    out["bb_pct_b"] = safe_divide(close - bb_lower, bb_upper - bb_lower)

    # Keltner Channels (EMA 20, ATR 20, mult 2)
    kc_ema_p = int(cfg["keltner_ema_period"])
    kc_atr_p = int(cfg["keltner_atr_period"])
    kc_mult = float(cfg["keltner_multiplier"])
    kc_mid = ema_series(close, kc_ema_p)
    kc_atr = wilder_rma(tr, kc_atr_p)
    out["kc_mid"] = kc_mid
    out["kc_upper"] = kc_mid + kc_mult * kc_atr
    out["kc_lower"] = kc_mid - kc_mult * kc_atr

    # Rolling Standard Deviation
    for p in cfg["std_periods"]:
        out[f"rolling_std_{p}"] = close.rolling(window=p, min_periods=p).std(ddof=0)

    # Historical Volatility (annualized log returns)
    with np.errstate(divide="ignore", invalid="ignore"):
        log_ret = np.log(safe_divide(close, prev_close))
    log_ret_s = pd.Series(log_ret, index=out.index, dtype="float64")
    for p in cfg["hv_periods"]:
        out[f"hv_{p}"] = log_ret_s.rolling(window=p, min_periods=p).std(ddof=1) * ann_factor * 100.0

    availability = {col: bool(out[col].notna().any()) for col in out.columns}
    return IndicatorResult(
        indicator_id=VOLATILITY_DEFINITION.indicator_id,
        version=VOLATILITY_DEFINITION.version,
        data=out,
        availability=availability,
    )


REGISTRY.register(VOLATILITY_DEFINITION, compute_volatility_indicators)
