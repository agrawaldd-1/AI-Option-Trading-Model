from datetime import time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.services.indicators.base import IndicatorDefinition, IndicatorResult, safe_divide
from app.services.indicators.configuration import DEFAULT_STRUCTURE_CONFIG
from app.services.indicators.registry import REGISTRY
from app.services.indicators.validation import validate_ohlcv_dataframe

IST = ZoneInfo("Asia/Kolkata")

PRICE_LEVELS_DEFINITION = IndicatorDefinition(
    indicator_id="price_levels_suite",
    name="Session Price Levels, CPR, Pivot Points & Opening Range",
    category="levels",
    input_fields=("open", "high", "low", "close", "timestamp"),
    default_params=DEFAULT_STRUCTURE_CONFIG,
    warmup_periods=2,
    supported_timeframes=("1d", "1h", "15m", "5m"),
    output_fields=(
        "pdh", "pdl", "pdc", "pwh", "pwl",
        "day_open", "opening_gap", "opening_gap_pct",
        "orh_15", "orl_15", "orh_30", "orl_30",
        "pivot", "cpr_bc", "cpr_tc", "cpr_top", "cpr_bottom",
        "r1", "r2", "r3", "s1", "s2", "s3",
        "dist_pdh_pct", "dist_pdl_pct", "dist_pdc_pct", "dist_pivot_pct",
    ),
    calculation_method="Previous completed NSE session PDH/PDL/PDC/CPR/Pivots; exact 5m-backed completed ORH/ORL",
    version="1.0.1",
)

TF_CLOSE_DELTAS = {
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "1d": timedelta(0),
}


def compute_price_levels(
    df: pd.DataFrame,
    params: dict[str, Any] | None = None,
) -> IndicatorResult:
    """Compute causal PDH/PDL/PDC, PWH/PWL, CPR, Pivots, and complete 5m-backed Opening Range."""
    cfg = params or {}
    timeframe = str(cfg.get("timeframe", "5m")).lower()
    data = validate_ohlcv_dataframe(df)
    out = pd.DataFrame(index=data.index)
    if data.empty or "timestamp" not in data.columns:
        return IndicatorResult(indicator_id=PRICE_LEVELS_DEFINITION.indicator_id, version=PRICE_LEVELS_DEFINITION.version, data=out)

    ts_utc = pd.to_datetime(data["timestamp"], utc=True)
    ts_ist = ts_utc.dt.tz_convert(IST)
    close_ts_ist = (ts_utc + TF_CLOSE_DELTAS.get(timeframe, timedelta(0))).dt.tz_convert(IST)
    session_dates = ts_ist.dt.date
    iso_weeks = ts_ist.dt.isocalendar().year.astype(str) + "-" + ts_ist.dt.isocalendar().week.astype(str)
    close_times = close_ts_ist.dt.time

    # Previous completed trading session OHLC
    daily_agg = data.assign(_d=session_dates).groupby("_d", sort=True).agg(
        d_open=("open", "first"),
        d_high=("high", "max"),
        d_low=("low", "min"),
        d_close=("close", "last"),
    )
    prev_daily = daily_agg.shift(1)

    out["pdh"] = session_dates.map(prev_daily["d_high"]).astype("float64")
    out["pdl"] = session_dates.map(prev_daily["d_low"]).astype("float64")
    out["pdc"] = session_dates.map(prev_daily["d_close"]).astype("float64")

    # Previous completed trading week High/Low
    weekly_agg = data.assign(_w=iso_weeks).groupby("_w", sort=False).agg(
        w_high=("high", "max"),
        w_low=("low", "min"),
    )
    prev_weekly = weekly_agg.shift(1)
    out["pwh"] = iso_weeks.map(prev_weekly["w_high"]).astype("float64")
    out["pwl"] = iso_weeks.map(prev_weekly["w_low"]).astype("float64")

    # Current session open & opening gap (known at 09:15 open)
    out["day_open"] = session_dates.map(daily_agg["d_open"]).astype("float64")
    out["opening_gap"] = out["day_open"] - out["pdc"]
    out["opening_gap_pct"] = safe_divide(out["opening_gap"], out["pdc"]) * 100.0

    # Classic Pivot Points & Normalized CPR from previous completed session
    p = (out["pdh"] + out["pdl"] + out["pdc"]) / 3.0
    bc = (out["pdh"] + out["pdl"]) / 2.0
    tc = 2.0 * p - bc
    out["pivot"] = p
    out["cpr_bc"] = bc
    out["cpr_tc"] = tc
    out["cpr_top"] = np.maximum(tc, bc)
    out["cpr_bottom"] = np.minimum(tc, bc)
    out["r1"] = 2.0 * p - out["pdl"]
    out["s1"] = 2.0 * p - out["pdh"]
    out["r2"] = p + (out["pdh"] - out["pdl"])
    out["s2"] = p - (out["pdh"] - out["pdl"])
    out["r3"] = out["pdh"] + 2.0 * (p - out["pdl"])
    out["s3"] = out["pdl"] - 2.0 * (out["pdh"] - p)

    # Opening Range High/Low: strictly requires 5m bars (no higher-timeframe fallback)
    # and all expected 5m bars (3 for OR15, 6 for OR30), exposed when candle_close_time >= 09:30 / 09:45.
    lower_tf_df = cfg.get("lower_tf_df")
    or_source = None
    if isinstance(lower_tf_df, pd.DataFrame) and not lower_tf_df.empty:
        or_source = validate_ohlcv_dataframe(lower_tf_df)
    elif timeframe == "5m":
        or_source = data

    if or_source is not None and not or_source.empty:
        or_ts_ist = pd.to_datetime(or_source["timestamp"], utc=True).dt.tz_convert(IST)
        or_dates = or_ts_ist.dt.date
        or_times = or_ts_ist.dt.time

        or15_mask = (or_times >= time(9, 15)) & (or_times < time(9, 30))
        or30_mask = (or_times >= time(9, 15)) & (or_times < time(9, 45))

        or15_df = or_source[or15_mask].assign(_d=or_dates[or15_mask]).groupby("_d").agg(
            orh=("high", "max"), orl=("low", "min"), cnt=("high", "count")
        )
        or15_df = or15_df[or15_df["cnt"] == 3]

        or30_df = or_source[or30_mask].assign(_d=or_dates[or30_mask]).groupby("_d").agg(
            orh=("high", "max"), orl=("low", "min"), cnt=("high", "count")
        )
        or30_df = or30_df[or30_df["cnt"] == 6]

        out["orh_15"] = np.where(close_times >= time(9, 30), session_dates.map(or15_df["orh"]), np.nan)
        out["orl_15"] = np.where(close_times >= time(9, 30), session_dates.map(or15_df["orl"]), np.nan)
        out["orh_30"] = np.where(close_times >= time(9, 45), session_dates.map(or30_df["orh"]), np.nan)
        out["orl_30"] = np.where(close_times >= time(9, 45), session_dates.map(or30_df["orl"]), np.nan)
    else:
        out["orh_15"] = np.nan
        out["orl_15"] = np.nan
        out["orh_30"] = np.nan
        out["orl_30"] = np.nan

    close = data["close"]
    out["dist_pdh_pct"] = safe_divide(close - out["pdh"], out["pdh"]) * 100.0
    out["dist_pdl_pct"] = safe_divide(close - out["pdl"], out["pdl"]) * 100.0
    out["dist_pdc_pct"] = safe_divide(close - out["pdc"], out["pdc"]) * 100.0
    out["dist_pivot_pct"] = safe_divide(close - out["pivot"], out["pivot"]) * 100.0

    availability = {col: bool(out[col].notna().any()) for col in out.columns}
    return IndicatorResult(
        indicator_id=PRICE_LEVELS_DEFINITION.indicator_id,
        version=PRICE_LEVELS_DEFINITION.version,
        data=out,
        availability=availability,
    )


REGISTRY.register(PRICE_LEVELS_DEFINITION, compute_price_levels)
