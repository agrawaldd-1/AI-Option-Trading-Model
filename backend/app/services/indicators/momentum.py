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
from app.services.indicators.configuration import DEFAULT_MOMENTUM_CONFIG
from app.services.indicators.registry import REGISTRY
from app.services.indicators.validation import validate_ohlcv_dataframe

MOMENTUM_DEFINITION = IndicatorDefinition(
    indicator_id="momentum_suite",
    name="Momentum & Oscillators Suite",
    category="momentum",
    input_fields=("high", "low", "close"),
    default_params=DEFAULT_MOMENTUM_CONFIG,
    warmup_periods=35,
    supported_timeframes=("1d", "1h", "15m", "5m"),
    output_fields=(
        "rsi_14", "rsi_slope", "rsi_overbought", "rsi_oversold",
        "macd", "macd_signal", "macd_hist", "macd_cross",
        "stoch_rsi_k", "stoch_rsi_d",
        "roc_5", "roc_10", "roc_20", "momentum_10", "williams_r_14", "cci_20",
    ),
    calculation_method="Wilder RSI, EMA MACD, StochRSI, ROC, Williams %R, Lambert CCI",
    version="1.0.0",
)


def compute_momentum_indicators(
    df: pd.DataFrame,
    params: dict[str, Any] | None = None,
) -> IndicatorResult:
    """Compute causal momentum indicators with explicit zero-denominator & constant-price handling."""
    cfg = {**DEFAULT_MOMENTUM_CONFIG, **(params or {})}
    data = validate_ohlcv_dataframe(df)
    out = pd.DataFrame(index=data.index)
    if data.empty:
        return IndicatorResult(indicator_id=MOMENTUM_DEFINITION.indicator_id, version=MOMENTUM_DEFINITION.version, data=out)

    close = data["close"]
    high = data["high"]
    low = data["low"]

    # RSI (Wilder)
    rsi_p = int(cfg["rsi_period"])
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = wilder_rma(gain, rsi_p)
    avg_loss = wilder_rma(loss, rsi_p)

    # Constant price -> avg_gain == 0 and avg_loss == 0 -> neutral 50.0; avg_loss == 0 & gain > 0 -> 100.0
    rs = safe_divide(avg_gain, avg_loss)
    rsi = np.where(
        avg_gain.isna() | avg_loss.isna(),
        np.nan,
        np.where((avg_gain == 0) & (avg_loss == 0), 50.0, np.where(avg_loss == 0, 100.0, 100.0 - (100.0 / (1.0 + rs)))),
    )
    out[f"rsi_{rsi_p}"] = pd.Series(rsi, index=out.index, dtype="float64")
    out["rsi_slope"] = out[f"rsi_{rsi_p}"] - out[f"rsi_{rsi_p}"].shift(3)
    out["rsi_overbought"] = np.where(out[f"rsi_{rsi_p}"].notna(), out[f"rsi_{rsi_p}"] >= float(cfg["rsi_overbought"]), np.nan)
    out["rsi_oversold"] = np.where(out[f"rsi_{rsi_p}"].notna(), out[f"rsi_{rsi_p}"] <= float(cfg["rsi_oversold"]), np.nan)

    # MACD
    fast = int(cfg["macd_fast"])
    slow = int(cfg["macd_slow"])
    sig = int(cfg["macd_signal"])
    macd_line = ema_series(close, fast) - ema_series(close, slow)
    signal_line = ema_series(macd_line.dropna(), sig).reindex(out.index)
    hist = macd_line - signal_line
    out["macd"] = macd_line
    out["macd_signal"] = signal_line
    out["macd_hist"] = hist
    prev_h = hist.shift(1)
    out["macd_cross"] = np.where(
        prev_h.isna() | hist.isna(),
        0,
        np.where((prev_h <= 0) & (hist > 0), 1, np.where((prev_h >= 0) & (hist < 0), -1, 0)),
    )
    out["macd_hist_expanding"] = np.where(
        hist.notna() & prev_h.notna(),
        hist.abs() > prev_h.abs(),
        np.nan,
    )

    # Stochastic RSI (14, 14, 3, 3)
    rsi_s = out[f"rsi_{rsi_p}"]
    stoch_p = int(cfg["stoch_k_period"])
    rsi_min = rsi_s.rolling(window=stoch_p, min_periods=stoch_p).min()
    rsi_max = rsi_s.rolling(window=stoch_p, min_periods=stoch_p).max()
    raw_stoch_rsi = safe_divide(rsi_s - rsi_min, rsi_max - rsi_min) * 100.0
    # If rsi_max == rsi_min on valid window (constant RSI), set 50.0 instead of NaN
    raw_stoch_rsi = pd.Series(
        np.where(rsi_min.notna() & (rsi_max == rsi_min), 50.0, raw_stoch_rsi),
        index=out.index,
        dtype="float64",
    )
    out["stoch_rsi_k"] = sma_series(raw_stoch_rsi, int(cfg["stoch_k_smooth"]))
    out["stoch_rsi_d"] = sma_series(out["stoch_rsi_k"], int(cfg["stoch_d_smooth"]))

    # ROC & Momentum
    for p in cfg["roc_periods"]:
        out[f"roc_{p}"] = safe_divide(close - close.shift(p), close.shift(p)) * 100.0

    mom_p = int(cfg["momentum_period"])
    out[f"momentum_{mom_p}"] = close - close.shift(mom_p)
    out["momentum_accel"] = out[f"momentum_{mom_p}"] - out[f"momentum_{mom_p}"].shift(1)

    # Williams %R (14)
    wr_p = int(cfg["williams_r_period"])
    hh = high.rolling(window=wr_p, min_periods=wr_p).max()
    ll = low.rolling(window=wr_p, min_periods=wr_p).min()
    out[f"williams_r_{wr_p}"] = -100.0 * safe_divide(hh - close, hh - ll)

    # CCI (20)
    cci_p = int(cfg["cci_period"])
    tp = (high + low + close) / 3.0
    tp_sma = sma_series(tp, cci_p)
    mad = tp.rolling(window=cci_p, min_periods=cci_p).apply(
        lambda x: float(np.mean(np.abs(x - np.mean(x)))), raw=True
    )
    out[f"cci_{cci_p}"] = safe_divide(tp - tp_sma, 0.015 * mad)

    availability = {col: bool(out[col].notna().any()) for col in out.columns}
    return IndicatorResult(
        indicator_id=MOMENTUM_DEFINITION.indicator_id,
        version=MOMENTUM_DEFINITION.version,
        data=out,
        availability=availability,
    )


REGISTRY.register(MOMENTUM_DEFINITION, compute_momentum_indicators)
