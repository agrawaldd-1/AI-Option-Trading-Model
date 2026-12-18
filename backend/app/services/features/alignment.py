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


def build_point_in_time_mtf_dataset(
    db: Session,
    nifty_id: int,
    vix_id: int | None = None,
    feature_version: str = "1.0.1",
    limit_5m: int = 200,
) -> pd.DataFrame:
    """
    Build a combined point-in-time multi-timeframe dataset on 5m base bars,
    joining 15m, 1h, 1d NIFTY features and optional India VIX features strictly by available_at.
    """
    from app.models.features import MarketFeature

    def _load_tf_df(inst_id: int, tf: str, lim: int) -> pd.DataFrame:
        rows = list(
            db.execute(
                select(MarketFeature)
                .where(
                    MarketFeature.instrument_id == inst_id,
                    MarketFeature.timeframe == tf,
                    MarketFeature.feature_version == feature_version,
                )
                .order_by(MarketFeature.timestamp.desc())
                .limit(lim)
            )
            .scalars()
            .all()
        )
        if not rows:
            return pd.DataFrame()
        rows.reverse()
        records = []
        for r in rows:
            rec = {"timestamp": r.timestamp, "available_at": r.available_at}
            for k in ("ema_5", "ema_21", "sma_50", "sma_200", "adx_14", "supertrend_direction", "rsi_14", "macd", "atr_14"):
                if k in r.features_json:
                    rec[k] = r.features_json[k]
            if "ema_ribbon_alignment" in r.features_json:
                rec["ema_ribbon_alignment"] = r.features_json["ema_ribbon_alignment"]
            records.append(rec)
        return pd.DataFrame(records)

    base_5m = _load_tf_df(nifty_id, "5m", limit_5m)
    if base_5m.empty:
        return base_5m

    htf: dict[str, pd.DataFrame] = {}
    for tf, lim in (("15m", limit_5m), ("1h", limit_5m // 2), ("1d", 60)):
        df_tf = _load_tf_df(nifty_id, tf, lim)
        if not df_tf.empty:
            htf[tf] = df_tf

    if vix_id is not None:
        vix_5m = _load_tf_df(vix_id, "5m", limit_5m)
        if not vix_5m.empty:
            htf["vix_5m"] = vix_5m

    return align_multi_timeframe_features(base_5m, htf)
