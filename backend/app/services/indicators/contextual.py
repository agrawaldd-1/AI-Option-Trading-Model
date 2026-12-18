from datetime import date, time
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.services.indicators.base import IndicatorDefinition, IndicatorResult
from app.services.indicators.registry import REGISTRY

IST = ZoneInfo("Asia/Kolkata")
NSE_OPEN_MIN = 9 * 60 + 15
NSE_CLOSE_MIN = 15 * 60 + 30
SESSION_TOTAL_MIN = NSE_CLOSE_MIN - NSE_OPEN_MIN  # 375 minutes

CONTEXTUAL_DEFINITION = IndicatorDefinition(
    indicator_id="contextual_suite",
    name="Time-Based & Expiry Contextual Features",
    category="contextual",
    input_fields=("timestamp",),
    default_params={},
    warmup_periods=1,
    supported_timeframes=("1d", "1h", "15m", "5m"),
    output_fields=(
        "day_of_week",
        "minutes_since_open",
        "minutes_until_close",
        "session_progress",
        "session_phase",
        "is_expiry_day",
        "days_to_expiry",
    ),
    calculation_method="Asia/Kolkata session progress and actual historical expiry calendar",
    version="1.0.0",
)


def compute_contextual_features(
    df: pd.DataFrame,
    params: dict[str, Any] | None = None,
) -> IndicatorResult:
    """Compute causal time-of-day and expiry-calendar features."""
    cfg = params or {}
    expiry_dates: set[date] = set(cfg.get("expiry_dates") or [])
    contract_expiry: date | None = cfg.get("contract_expiry")

    out = pd.DataFrame(index=df.index)
    if df.empty or "timestamp" not in df.columns:
        return IndicatorResult(
            indicator_id=CONTEXTUAL_DEFINITION.indicator_id,
            version=CONTEXTUAL_DEFINITION.version,
            data=out,
        )

    ts_ist = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert(IST)
    out["day_of_week"] = ts_ist.dt.weekday.astype(int)

    mins = ts_ist.dt.hour * 60 + ts_ist.dt.minute
    since_open = (mins - NSE_OPEN_MIN).clip(lower=0, upper=SESSION_TOTAL_MIN)
    until_close = (NSE_CLOSE_MIN - mins).clip(lower=0, upper=SESSION_TOTAL_MIN)

    out["minutes_since_open"] = since_open.astype(int)
    out["minutes_until_close"] = until_close.astype(int)
    out["session_progress"] = (since_open / float(SESSION_TOTAL_MIN)).round(4)

    phases = np.where(
        since_open < 45,
        "OPENING",
        np.where(until_close <= 45, "CLOSING", "MID"),
    )
    out["session_phase"] = pd.Series(phases, index=out.index, dtype="object")

    session_d = ts_ist.dt.date
    if expiry_dates:
        out["is_expiry_day"] = session_d.isin(expiry_dates)
    elif contract_expiry is not None:
        out["is_expiry_day"] = session_d == contract_expiry
    else:
        out["is_expiry_day"] = pd.Series(np.nan, index=out.index, dtype="float64")

    if contract_expiry is not None:
        out["days_to_expiry"] = session_d.apply(lambda d: (contract_expiry - d).days).astype(int)
    else:
        out["days_to_expiry"] = np.nan

    availability = {col: bool(out[col].notna().any()) for col in out.columns}
    return IndicatorResult(
        indicator_id=CONTEXTUAL_DEFINITION.indicator_id,
        version=CONTEXTUAL_DEFINITION.version,
        data=out,
        availability=availability,
    )


REGISTRY.register(CONTEXTUAL_DEFINITION, compute_contextual_features)
