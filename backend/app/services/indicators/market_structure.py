from typing import Any

import numpy as np
import pandas as pd

from app.services.indicators.base import IndicatorDefinition, IndicatorResult
from app.services.indicators.configuration import DEFAULT_STRUCTURE_CONFIG
from app.services.indicators.registry import REGISTRY
from app.services.indicators.validation import validate_ohlcv_dataframe

STRUCTURE_DEFINITION = IndicatorDefinition(
    indicator_id="market_structure_suite",
    name="Causal Market Structure (Swings, HH/HL/LH/LL, BOS, CHoCH)",
    category="structure",
    input_fields=("high", "low", "close", "timestamp"),
    default_params=DEFAULT_STRUCTURE_CONFIG,
    warmup_periods=20,
    supported_timeframes=("1d", "1h", "15m", "5m"),
    output_fields=(
        "rolling_high_20", "rolling_low_20",
        "confirmed_swing_high", "confirmed_swing_low",
        "swing_high_event_ts", "swing_low_event_ts",
        "structure_label", "market_bias", "bos_event", "choch_event",
        "nearest_resistance", "nearest_support",
    ),
    calculation_method="Causal right-confirmed swing detection (swings exposed only at i + swing_right)",
    version="1.0.0",
)


def compute_market_structure(
    df: pd.DataFrame,
    params: dict[str, Any] | None = None,
) -> IndicatorResult:
    """Detect causal swings, HH/HL/LH/LL, BOS, CHoCH, and support/resistance without look-ahead."""
    cfg = {**DEFAULT_STRUCTURE_CONFIG, **(params or {})}
    left = int(cfg["swing_left"])
    right = int(cfg["swing_right"])
    roll_p = int(cfg["rolling_high_low_period"])

    data = validate_ohlcv_dataframe(df)
    out = pd.DataFrame(index=data.index)
    if data.empty:
        return IndicatorResult(indicator_id=STRUCTURE_DEFINITION.indicator_id, version=STRUCTURE_DEFINITION.version, data=out)

    high = data["high"].to_numpy(dtype=float)
    low = data["low"].to_numpy(dtype=float)
    close = data["close"].to_numpy(dtype=float)
    ts_col = data["timestamp"].tolist() if "timestamp" in data.columns else [None] * len(data)
    n = len(data)

    out[f"rolling_high_{roll_p}"] = data["high"].rolling(window=roll_p, min_periods=roll_p).max()
    out[f"rolling_low_{roll_p}"] = data["low"].rolling(window=roll_p, min_periods=roll_p).min()

    conf_sh = np.full(n, np.nan, dtype=float)
    conf_sl = np.full(n, np.nan, dtype=float)
    sh_event_ts: list[Any] = [None] * n
    sl_event_ts: list[Any] = [None] * n
    struct_label: list[str | None] = [None] * n
    market_bias: list[str] = ["NEUTRAL"] * n
    bos_event = np.zeros(n, dtype=int)
    choch_event = np.zeros(n, dtype=int)
    nearest_res = np.full(n, np.nan, dtype=float)
    nearest_sup = np.full(n, np.nan, dtype=float)

    last_sh: float | None = None
    prev_sh: float | None = None
    last_sl: float | None = None
    prev_sl: float | None = None
    current_bias = "NEUTRAL"
    broken_sh = False
    broken_sl = False

    for i in range(left + right, n):
        pivot_idx = i - right
        win_start = pivot_idx - left
        win_end = i + 1  # inclusive of right-side confirmation candle i

        # Swing High confirmed ONLY at bar i (never exposed at pivot_idx)
        p_high = high[pivot_idx]
        if np.isfinite(p_high) and p_high == np.max(high[win_start:win_end]):
            conf_sh[i] = p_high
            sh_event_ts[i] = ts_col[pivot_idx]
            prev_sh = last_sh
            last_sh = p_high
            broken_sh = False
            if prev_sh is not None:
                struct_label[i] = "HH" if last_sh > prev_sh else "LH"

        # Swing Low confirmed ONLY at bar i
        p_low = low[pivot_idx]
        if np.isfinite(p_low) and p_low == np.min(low[win_start:win_end]):
            conf_sl[i] = p_low
            sl_event_ts[i] = ts_col[pivot_idx]
            prev_sl = last_sl
            last_sl = p_low
            broken_sl = False
            if prev_sl is not None:
                lbl = "HL" if last_sl > prev_sl else "LL"
                struct_label[i] = f"{struct_label[i]}/{lbl}" if struct_label[i] else lbl

        # BOS / CHoCH on bar i close against previously confirmed swings
        c_val = close[i]
        if last_sh is not None and not broken_sh and c_val > last_sh:
            broken_sh = True
            if current_bias == "BEARISH":
                choch_event[i] = 1
            else:
                bos_event[i] = 1
            current_bias = "BULLISH"
        elif last_sl is not None and not broken_sl and c_val < last_sl:
            broken_sl = True
            if current_bias == "BULLISH":
                choch_event[i] = -1
            else:
                bos_event[i] = -1
            current_bias = "BEARISH"

        market_bias[i] = current_bias
        if last_sh is not None:
            nearest_res[i] = last_sh
        if last_sl is not None:
            nearest_sup[i] = last_sl

    out["confirmed_swing_high"] = conf_sh
    out["confirmed_swing_low"] = conf_sl
    out["swing_high_event_ts"] = pd.Series(sh_event_ts, index=out.index, dtype="object")
    out["swing_low_event_ts"] = pd.Series(sl_event_ts, index=out.index, dtype="object")
    out["structure_label"] = pd.Series(struct_label, index=out.index, dtype="object")
    out["market_bias"] = pd.Series(market_bias, index=out.index, dtype="object")
    out["bos_event"] = bos_event
    out["choch_event"] = choch_event
    out["nearest_resistance"] = nearest_res
    out["nearest_support"] = nearest_sup

    availability = {col: bool(out[col].notna().any()) for col in out.columns}
    return IndicatorResult(
        indicator_id=STRUCTURE_DEFINITION.indicator_id,
        version=STRUCTURE_DEFINITION.version,
        data=out,
        availability=availability,
    )


REGISTRY.register(STRUCTURE_DEFINITION, compute_market_structure)
