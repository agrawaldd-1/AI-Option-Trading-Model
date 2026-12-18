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
from app.services.indicators.configuration import DEFAULT_TREND_CONFIG
from app.services.indicators.registry import REGISTRY
from app.services.indicators.validation import validate_ohlcv_dataframe

TREND_DEFINITION = IndicatorDefinition(
    indicator_id="trend_suite",
    name="Trend Indicators & EMA Ribbon",
    category="trend",
    input_fields=("open", "high", "low", "close"),
    default_params=DEFAULT_TREND_CONFIG,
    warmup_periods=200,
    supported_timeframes=("1d", "1h", "15m", "5m"),
    output_fields=(
        "ema_5", "ema_10", "ema_13", "ema_21", "ema_34", "ema_45",
        "sma_20", "sma_50", "sma_200",
        "adx_14", "plus_di_14", "minus_di_14",
        "supertrend", "supertrend_direction",
        "ema_ribbon_alignment", "ema_ribbon_spread",
    ),
    calculation_method="SMA-seeded EMA, Wilder RMA for ADX/DI, ATR-10x3 Supertrend",
    version="1.0.0",
)


def compute_trend_indicators(
    df: pd.DataFrame,
    params: dict[str, Any] | None = None,
) -> IndicatorResult:
    """Compute causal trend indicators, EMA ribbon, ADX/DI, and Supertrend."""
    cfg = {**DEFAULT_TREND_CONFIG, **(params or {})}
    data = validate_ohlcv_dataframe(df)
    out = pd.DataFrame(index=data.index)
    if data.empty:
        return IndicatorResult(indicator_id=TREND_DEFINITION.indicator_id, version=TREND_DEFINITION.version, data=out)

    close = data["close"]
    high = data["high"]
    low = data["low"]
    slope_lb = int(cfg["slope_lookback"])

    ema_cols: list[str] = []
    for p in cfg["ema_periods"]:
        col = f"ema_{p}"
        ema_cols.append(col)
        out[col] = ema_series(close, p)
        out[f"dist_{col}_pct"] = safe_divide(close - out[col], out[col]) * 100.0
        out[f"{col}_slope"] = safe_divide(out[col] - out[col].shift(slope_lb), out[col].shift(slope_lb)) * 100.0

    for p in cfg["sma_periods"]:
        col = f"sma_{p}"
        out[col] = sma_series(close, p)
        out[f"dist_{col}_pct"] = safe_divide(close - out[col], out[col]) * 100.0

    # EMA Ribbon alignment, spread, compression/expansion
    if len(ema_cols) >= 2:
        ribbon_vals = out[ema_cols]
        all_valid = ribbon_vals.notna().all(axis=1)
        is_bull = pd.Series(True, index=out.index)
        is_bear = pd.Series(True, index=out.index)
        for i in range(len(ema_cols) - 1):
            is_bull = is_bull & (out[ema_cols[i]] > out[ema_cols[i + 1]])
            is_bear = is_bear & (out[ema_cols[i]] < out[ema_cols[i + 1]])

        alignment = np.where(~all_valid, None, np.where(is_bull, "BULLISH", np.where(is_bear, "BEARISH", "MIXED")))
        out["ema_ribbon_alignment"] = pd.Series(alignment, index=out.index, dtype="object")

        spread = safe_divide(ribbon_vals.max(axis=1) - ribbon_vals.min(axis=1), close) * 100.0
        out["ema_ribbon_spread"] = spread
        out["ema_ribbon_expanding"] = np.where(
            spread.notna() & spread.shift(1).notna(),
            spread > spread.shift(1),
            np.nan,
        )

    # Crossovers (EMA 5/21 and Price/EMA21)
    if "ema_5" in out and "ema_21" in out:
        prev_diff = out["ema_5"].shift(1) - out["ema_21"].shift(1)
        curr_diff = out["ema_5"] - out["ema_21"]
        out["ema_5_21_cross"] = np.where(
            prev_diff.isna() | curr_diff.isna(),
            0,
            np.where((prev_diff <= 0) & (curr_diff > 0), 1, np.where((prev_diff >= 0) & (curr_diff < 0), -1, 0)),
        )
    if "ema_21" in out:
        prev_p = close.shift(1) - out["ema_21"].shift(1)
        curr_p = close - out["ema_21"]
        out["price_ema_21_cross"] = np.where(
            prev_p.isna() | curr_p.isna(),
            0,
            np.where((prev_p <= 0) & (curr_p > 0), 1, np.where((prev_p >= 0) & (curr_p < 0), -1, 0)),
        )

    # Wilder ADX / +DI / -DI
    adx_p = int(cfg["adx_period"])
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low).abs(), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    up_move = high - high.shift(1)
    down_move = low.shift(1) - low
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=out.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=out.index)

    atr_adx = wilder_rma(tr, adx_p)
    plus_di = 100.0 * safe_divide(wilder_rma(plus_dm, adx_p), atr_adx)
    minus_di = 100.0 * safe_divide(wilder_rma(minus_dm, adx_p), atr_adx)
    dx = 100.0 * safe_divide((plus_di - minus_di).abs(), plus_di + minus_di)
    adx = wilder_rma(dx, adx_p)

    out[f"plus_di_{adx_p}"] = plus_di
    out[f"minus_di_{adx_p}"] = minus_di
    out[f"adx_{adx_p}"] = adx
    out["adx_trend_strong"] = np.where(adx.notna(), adx >= 25.0, np.nan)

    # Supertrend (ATR 10, mult 3)
    st_p = int(cfg["supertrend_atr_period"])
    st_m = float(cfg["supertrend_multiplier"])
    st_atr = wilder_rma(tr, st_p)
    hl2 = (high + low) / 2.0
    basic_upper = hl2 + st_m * st_atr
    basic_lower = hl2 - st_m * st_atr

    n = len(data)
    final_upper = np.full(n, np.nan, dtype=float)
    final_lower = np.full(n, np.nan, dtype=float)
    supertrend = np.full(n, np.nan, dtype=float)
    st_dir = np.full(n, np.nan, dtype=float)

    c_arr = close.to_numpy(dtype=float)
    bu_arr = basic_upper.to_numpy(dtype=float)
    bl_arr = basic_lower.to_numpy(dtype=float)

    for i in range(n):
        if np.isnan(bu_arr[i]) or np.isnan(bl_arr[i]):
            continue
        if i == 0 or np.isnan(final_upper[i - 1]):
            final_upper[i] = bu_arr[i]
            final_lower[i] = bl_arr[i]
            st_dir[i] = 1.0 if c_arr[i] >= final_lower[i] else -1.0
            supertrend[i] = final_lower[i] if st_dir[i] == 1.0 else final_upper[i]
            continue

        final_upper[i] = (
            bu_arr[i] if (bu_arr[i] < final_upper[i - 1] or c_arr[i - 1] > final_upper[i - 1]) else final_upper[i - 1]
        )
        final_lower[i] = (
            bl_arr[i] if (bl_arr[i] > final_lower[i - 1] or c_arr[i - 1] < final_lower[i - 1]) else final_lower[i - 1]
        )

        if st_dir[i - 1] == 1.0:
            if c_arr[i] < final_lower[i]:
                st_dir[i] = -1.0
                supertrend[i] = final_upper[i]
            else:
                st_dir[i] = 1.0
                supertrend[i] = final_lower[i]
        else:
            if c_arr[i] > final_upper[i]:
                st_dir[i] = 1.0
                supertrend[i] = final_lower[i]
            else:
                st_dir[i] = -1.0
                supertrend[i] = final_upper[i]

    out["supertrend"] = supertrend
    out["supertrend_direction"] = st_dir

    availability = {col: bool(out[col].notna().any()) for col in out.columns}
    return IndicatorResult(
        indicator_id=TREND_DEFINITION.indicator_id,
        version=TREND_DEFINITION.version,
        data=out,
        availability=availability,
    )


REGISTRY.register(TREND_DEFINITION, compute_trend_indicators)
