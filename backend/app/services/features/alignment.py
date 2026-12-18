from datetime import date, timedelta

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle

TIMEFRAME_DURATION = {
    "1m": timedelta(minutes=1),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "1d": timedelta(0),  # 1d EOD candles are already timestamped at session close (15:30 IST)
}


def compute_available_at(
    timestamps: pd.Series,
    timeframe: str,
    source_versions: pd.Series | None = None,
) -> pd.Series:
    """
    Compute causal feature availability timestamp (candle_close_time).
    Handles 15:15-15:30 IST session-end partial 1H bars (15 min instead of 60 min).
    """
    ts_utc = pd.to_datetime(timestamps, utc=True)
    if timeframe == "1h" and source_versions is not None:
        is_partial = source_versions == "agg_5m_to_1h_session_end"
        offsets = pd.to_timedelta(
            is_partial.map(lambda p: 15 if p else 60),
            unit="m",
        )
        return ts_utc + offsets
    return ts_utc + TIMEFRAME_DURATION.get(timeframe, timedelta(0))


def align_multi_timeframe_features(
    base_df: pd.DataFrame,
    higher_tf_frames: dict[str, pd.DataFrame],
) -> pd.DataFrame:
    """
    Backward point-in-time join of higher-timeframe features onto base_df
    using each frame's `available_at` timestamp (strictly <= base available_at).
    """
    if base_df.empty:
        return base_df.copy()

    result = base_df.sort_values("available_at").reset_index(drop=True)

    for tf_label, htf_df in higher_tf_frames.items():
        if htf_df.empty:
            continue
        htf_sorted = htf_df.sort_values("available_at").reset_index(drop=True)
        feature_cols = [
            c for c in htf_sorted.columns if c not in ("timestamp", "available_at", "timeframe")
        ]
        renamed = htf_sorted[["available_at", *feature_cols]].rename(
            columns={c: f"{tf_label}__{c}" for c in feature_cols}
        )
        result = pd.merge_asof(
            result,
            renamed,
            on="available_at",
            direction="backward",
            allow_exact_matches=True,
        )

    return result


def get_common_date_coverage(
    db: Session,
    instrument_ids: list[int],
    timeframe: str = "1d",
) -> tuple[date | None, date | None]:
    """Return overlapping [max(min_date), min(max_date)] across instruments without extrapolating."""
    mins: list[date] = []
    maxs: list[date] = []
    for iid in instrument_ids:
        row = db.execute(
            select(func.min(MarketCandle.timestamp), func.max(MarketCandle.timestamp)).where(
                MarketCandle.instrument_id == iid,
                MarketCandle.timeframe == timeframe,
                MarketCandle.quality_status == "VALID",
            )
        ).one()
        if row[0] is None or row[1] is None:
            return None, None
        mins.append(row[0].date())
        maxs.append(row[1].date())
    start_d = max(mins)
    end_d = min(maxs)
    return (start_d, end_d) if start_d <= end_d else (None, None)
