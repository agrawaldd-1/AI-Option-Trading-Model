import json
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.market_data.services.trading_calendar import is_nse_trading_day
from app.models.chart_patterns import ChartPatternLifecycleEvent, DetectedChartPattern
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot
from app.models.patterns import DetectedPattern
from app.models.phase9_intelligence import MarketContextSnapshot, VolatilitySnapshot
from app.models.setups import DetectedSetup
from app.services.live_data.upstream_pipeline import _candle_close_time
from app.services.ml.configuration import load_ml_config
from app.services.ml.feature_registry import build_feature_registry
from app.services.ml.features.patterns import extract_pattern_features
from app.services.ml.features.price import extract_price_features
from app.services.ml.features.session import extract_session_features
from app.services.ml.features.setups import extract_setup_features
from app.services.ml.features.structure import extract_structure_features
from app.services.ml.features.technical import extract_technical_features
from app.services.ml.features.volatility import extract_volatility_features
from app.services.ml.frozen_policy import load_frozen_research_policy
from app.services.patterns.geometry import IST, CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.strategies.data_quality_filters import _trading_days_between

ONLINE_FEATURE_SOURCE_IDENTITY = "ONLINE_LIVE_FEATURES_V1"


def _load_canonical_99_feature_order() -> list[str]:
    try:
        policy = load_frozen_research_policy()
        schema_path = Path(policy["primary_candidate"]["feature_schema_path"])
        if schema_path.exists():
            raw = json.loads(schema_path.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                if isinstance(raw[0], dict) and "feature_name" in raw[0]:
                    return [str(x["feature_name"]) for x in raw]
                return [str(x) for x in raw]
    except Exception:
        pass
    cfg = load_ml_config()
    reg = build_feature_registry(
        include_derivatives=False,
        include_directional=False,
        schema_version=cfg.feature_schema_version,
    )
    return [f.feature_name for f in reg]


def _latest_feature_row(
    db: Session,
    *,
    instrument_id: int,
    timeframe: str,
    feature_version: str,
    avail_bound: datetime,
    candle_close_bound: datetime,
) -> dict[str, Any] | None:
    row = db.execute(
        select(
            MarketFeature.available_at,
            MarketFeature.candle_close_time,
            MarketFeature.timestamp,
            MarketFeature.quality_status,
            MarketFeature.source_dataset_version,
            MarketFeature.features_json,
        )
        .where(
            MarketFeature.instrument_id == instrument_id,
            MarketFeature.timeframe == timeframe,
            MarketFeature.feature_version == feature_version,
            MarketFeature.available_at <= avail_bound,
            MarketFeature.candle_close_time <= candle_close_bound,
        )
        .order_by(MarketFeature.candle_close_time.desc(), MarketFeature.available_at.desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    return {
        "_available_at": row[0],
        "_candle_close_time": row[1],
        "_timestamp": row[2],
        "_quality_status": row[3],
        "_source_dataset_version": row[4],
        **(row[5] or {}),
    }


def _latest_structure_row(
    db: Session,
    *,
    instrument_id: int,
    timeframe: str,
    structure_version: str,
    avail_bound: datetime,
    candle_close_bound: datetime,
) -> dict[str, Any] | None:
    rows = db.execute(
        select(
            StructureStateSnapshot.available_at,
            StructureStateSnapshot.timestamp,
            StructureStateSnapshot.structure_state,
            StructureStateSnapshot.last_swing_high,
            StructureStateSnapshot.last_swing_low,
            StructureStateSnapshot.premium_discount_zone,
        )
        .where(
            StructureStateSnapshot.instrument_id == instrument_id,
            StructureStateSnapshot.timeframe == timeframe,
            StructureStateSnapshot.structure_version == structure_version,
            StructureStateSnapshot.available_at <= avail_bound,
            StructureStateSnapshot.timestamp <= candle_close_bound,
        )
        .order_by(StructureStateSnapshot.timestamp.desc(), StructureStateSnapshot.available_at.desc())
        .limit(10)
    ).all()
    for row in rows:
        if _candle_close_time(row[1], timeframe) <= candle_close_bound:
            return {
                "available_at": row[0],
                "timestamp": row[1],
                "candle_close_time": _candle_close_time(row[1], timeframe),
                "structure_state": row[2],
                "last_swing_high": row[3],
                "last_swing_low": row[4],
                "premium_discount_zone": row[5],
            }
    return None


def _latest_rv(
    db: Session,
    *,
    timeframe: str,
    vol_version: str,
    avail_bound: datetime,
    candle_close_bound: datetime,
) -> tuple[float | None, datetime | None]:
    rows = db.execute(
        select(
            VolatilitySnapshot.available_at,
            VolatilitySnapshot.timestamp,
            VolatilitySnapshot.realized_volatility,
        )
        .where(
            VolatilitySnapshot.underlying == "NIFTY",
            VolatilitySnapshot.timeframe == timeframe,
            VolatilitySnapshot.configuration_version == vol_version,
            VolatilitySnapshot.available_at <= avail_bound,
            VolatilitySnapshot.timestamp <= candle_close_bound,
        )
        .order_by(VolatilitySnapshot.timestamp.desc(), VolatilitySnapshot.available_at.desc())
        .limit(10)
    ).all()
    for row in rows:
        if _candle_close_time(row[1], timeframe) <= candle_close_bound:
            return (float(row[2]) if row[2] is not None else None), row[0]
    return None, None


def compute_incremental_live_features(
    db: Session,
    *,
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: str = "5m",
    horizon_minutes: int = 15,
    max_staleness_seconds: float = 900.0,
    candle_timestamp: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    live_upstream_mode: bool = False,
    bypass_safety_gate_for_test: bool = False,
) -> dict[str, Any]:
    """
    Bounded causal incremental 99-feature assembler.
    - Never rebuilds the entire 89,775-bar historical dataset.
    - Never accepts precomputed reference dataframes.
    - Reuses the exact Phase 11 feature extractors over a bounded warm-up window.
    - Enforces actual source availability timestamps without backdating `available_at`.
    """
    if not bypass_safety_gate_for_test and not get_settings().LIVE_PIPELINE_INFERENCE_ENABLED:
        return {
            "status": "DISABLED_BY_SAFETY_LOCK",
            "reason": "LIVE_PIPELINE_INFERENCE_ENABLED is false until causal parity is verified.",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    eval_time = as_of_timestamp or datetime.now(timezone.utc)
    if eval_time.tzinfo is None:
        eval_time = eval_time.replace(tzinfo=timezone.utc)

    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "INSTRUMENT_NOT_FOUND",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    q = select(MarketCandle).where(
        MarketCandle.instrument_id == inst.id,
        MarketCandle.timeframe == timeframe,
        MarketCandle.quality_status == "VALID",
    )
    if candle_timestamp is not None:
        ts_c = candle_timestamp if candle_timestamp.tzinfo else candle_timestamp.replace(tzinfo=timezone.utc)
        q = q.where(MarketCandle.timestamp == ts_c)
    else:
        q = q.where(MarketCandle.timestamp <= eval_time - timedelta(minutes=5))

    latest = db.execute(q.order_by(MarketCandle.timestamp.desc()).limit(1)).scalar_one_or_none()
    if latest is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "NO_COMPLETED_CANDLES",
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    latest_close = _candle_close_time(latest.timestamp, timeframe)
    avail = latest.available_at or latest_close
    if avail.tzinfo is None:
        avail = avail.replace(tzinfo=timezone.utc)
    if latest_close > eval_time or avail > eval_time:
        return {
            "status": "FAILED_CLOSED",
            "reason": "CANDLE_FUTURE_AVAILABLE",
            "decision_timestamp": latest.timestamp.isoformat(),
            "candle_close_time": latest_close.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    age_sec = (eval_time - avail).total_seconds()
    if age_sec > max_staleness_seconds:
        return {
            "status": "STALE",
            "reason": f"FEATURES_STALE_{int(age_sec)}S",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    # Bounded 5m warm-up window (last 180 VALID bars <= latest.timestamp & available <= eval_time)
    c_rows = list(
        db.execute(
            select(
                MarketCandle.timestamp,
                MarketCandle.open,
                MarketCandle.high,
                MarketCandle.low,
                MarketCandle.close,
                MarketCandle.volume,
                MarketCandle.quality_status,
                MarketCandle.source_version,
            )
            .where(
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
                MarketCandle.timestamp <= latest.timestamp,
                or_(MarketCandle.available_at.is_(None), MarketCandle.available_at <= eval_time),
            )
            .order_by(MarketCandle.timestamp.desc())
            .limit(180)
        ).all()
    )
    bars: list[CandleBar] = []
    for r in reversed(c_rows):
        b = CandleBar(
            timestamp=r[0],
            candle_close_time=r[0] + timedelta(minutes=5),
            open=float(r[1]),
            high=float(r[2]),
            low=float(r[3]),
            close=float(r[4]),
            volume=int(r[5]),
            quality_status=r[6],
            source_version=r[7],
        )
        if is_valid_candle_bar(b, "5m"):
            bars.append(b)

    if not bars or bars[-1].timestamp != latest.timestamp:
        return {
            "status": "FAILED_CLOSED",
            "reason": "INVALID_TARGET_CANDLE",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    idx = len(bars) - 1
    bar = bars[idx]
    candle_close_bound = bar.candle_close_time
    # Separate candle close bound from actual inference-time availability bound:
    # - In live_upstream_mode, upstream records genuinely become available after candle close (<= eval_time),
    #   while candle_close_bound strictly excludes any subsequent candle's information.
    # - In historical parity mode, keep exact point_in_time.py semantics.
    avail_bound = eval_time if live_upstream_mode else (min(candle_close_bound, eval_time) if candle_timestamp is not None else eval_time)
    as_of = candle_close_bound if live_upstream_mode else avail_bound

    # Session OHLC & opening gap from bounded bars
    cur_sess_date = None
    sess_open = bar.open
    sess_high = bar.high
    sess_low = bar.low
    prev_day_close: float | None = None
    for i, b in enumerate(bars):
        d_ist = b.timestamp.astimezone(IST).date()
        if d_ist != cur_sess_date:
            if i > 0:
                prev_day_close = bars[i - 1].close
            cur_sess_date = d_ist
            sess_open = b.open
            sess_high = b.high
            sess_low = b.low
        else:
            sess_high = max(sess_high, b.high)
            sess_low = min(sess_low, b.low)
    gap_pct = ((sess_open - prev_day_close) / prev_day_close) if (prev_day_close and prev_day_close > 0) else 0.0

    cfg = load_ml_config()
    uv = cfg.upstream_versions
    mvp = cfg.missing_value_policy

    feat_ver = ONLINE_FEATURE_SOURCE_IDENTITY if live_upstream_mode else uv.features
    struct_ver = "1.0.1-live" if live_upstream_mode else uv.market_structure
    pat_ver = "1.0.0-live" if live_upstream_mode else uv.candlestick_patterns
    cp_ver = "1.0.1-live" if live_upstream_mode else uv.chart_patterns
    setup_ver = "1.0.1-live" if live_upstream_mode else uv.intraday_setups
    vol_ver = "1.0.1-live" if live_upstream_mode else uv.volatility

    f_5m = _latest_feature_row(db, instrument_id=inst.id, timeframe="5m", feature_version=feat_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    f_15m = _latest_feature_row(db, instrument_id=inst.id, timeframe="15m", feature_version=feat_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    f_1h = _latest_feature_row(db, instrument_id=inst.id, timeframe="1h", feature_version=feat_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    f_1d = _latest_feature_row(db, instrument_id=inst.id, timeframe="1d", feature_version=feat_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    if f_5m is None or f_15m is None or f_1h is None or f_1d is None:
        return {
            "status": "FAILED_CLOSED",
            "reason": "MISSING_MANDATORY_FEATURE_HISTORY",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    if any(f["_quality_status"] == "INVALID" for f in (f_5m, f_15m, f_1h, f_1d)):
        return {
            "status": "FAILED_CLOSED",
            "reason": "INVALID_UPSTREAM_FEATURE",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    d_ist = bar.timestamp.astimezone(IST).date()
    ref_5m = f_5m["_candle_close_time"] if live_upstream_mode else f_5m["_available_at"]
    ref_15m = f_15m["_candle_close_time"] if live_upstream_mode else f_15m["_available_at"]
    ref_1h = f_1h["_candle_close_time"] if live_upstream_mode else f_1h["_available_at"]
    ref_1d = f_1d["_candle_close_time"] if live_upstream_mode else f_1d["_available_at"]
    if (as_of - ref_5m) > timedelta(minutes=mvp.max_5m_feature_age_minutes):
        return {"status": "FAILED_CLOSED", "reason": "STALE_5M_FEATURE", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY, "feature_count": 0}
    if (as_of - ref_15m) > timedelta(minutes=mvp.max_15m_feature_age_minutes):
        return {"status": "FAILED_CLOSED", "reason": "STALE_15M_FEATURE", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY, "feature_count": 0}
    f1h_ist = ref_1h.astimezone(IST)
    as_of_ist = as_of.astimezone(IST)
    if f1h_ist.date() == d_ist:
        if (as_of - ref_1h) > timedelta(minutes=mvp.max_1h_feature_age_minutes):
            return {"status": "FAILED_CLOSED", "reason": "STALE_1H_FEATURE", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY, "feature_count": 0}
    else:
        td_diff_1h = _trading_days_between(f1h_ist.date(), d_ist)
        if td_diff_1h > 1 or (td_diff_1h == 1 and as_of_ist.time() >= datetime.min.time().replace(hour=10, minute=20)):
            return {"status": "FAILED_CLOSED", "reason": "STALE_1H_FEATURE", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY, "feature_count": 0}
    if _trading_days_between(ref_1d.astimezone(IST).date(), d_ist) > mvp.max_daily_feature_age_trading_days:
        return {"status": "FAILED_CLOSED", "reason": "STALE_1D_FEATURE", "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY, "feature_count": 0}

    # MarketContext & Volatility
    mcs_candidates = db.execute(
        select(
            MarketContextSnapshot.as_of,
            MarketContextSnapshot.volatility_regime,
            MarketContextSnapshot.event_risk,
            MarketContextSnapshot.freshness_metadata_json,
        )
        .where(
            MarketContextSnapshot.underlying == "NIFTY",
            MarketContextSnapshot.timeframe == "5m",
            MarketContextSnapshot.configuration_version == vol_ver,
            MarketContextSnapshot.as_of <= avail_bound,
        )
        .order_by(MarketContextSnapshot.as_of.desc())
        .limit(10)
    ).all()
    mcs_row = None
    for cand_m in mcs_candidates:
        if not live_upstream_mode:
            mcs_row = cand_m
            break
        fmeta = cand_m[3] or {}
        m_close_raw = fmeta.get("candle_close_time")
        m_ts_raw = fmeta.get("candle_timestamp")
        if m_close_raw:
            m_close_dt = datetime.fromisoformat(str(m_close_raw))
        elif m_ts_raw:
            m_close_dt = _candle_close_time(datetime.fromisoformat(str(m_ts_raw)), "5m")
        else:
            m_close_dt = cand_m[0]
        if m_close_dt.tzinfo is None:
            m_close_dt = m_close_dt.replace(tzinfo=timezone.utc)
        if m_close_dt <= candle_close_bound:
            mcs_row = cand_m
            break

    vsnap_candidates = db.execute(
        select(
            VolatilitySnapshot.available_at,
            VolatilitySnapshot.timestamp,
            VolatilitySnapshot.vix_value,
            VolatilitySnapshot.realized_volatility,
            VolatilitySnapshot.vix_pct_change,
        )
        .where(
            VolatilitySnapshot.underlying == "NIFTY",
            VolatilitySnapshot.timeframe == "5m",
            VolatilitySnapshot.configuration_version == vol_ver,
            VolatilitySnapshot.available_at <= avail_bound,
            VolatilitySnapshot.timestamp <= candle_close_bound,
        )
        .order_by(VolatilitySnapshot.timestamp.desc(), VolatilitySnapshot.available_at.desc())
        .limit(10)
    ).all()
    vsnap_5m = None
    for cand_v in vsnap_candidates:
        if _candle_close_time(cand_v[1], "5m") <= candle_close_bound:
            vsnap_5m = cand_v
            break

    m_ctx = {
        "as_of": mcs_row[0] if mcs_row else (vsnap_5m[0] if vsnap_5m else None),
        "volatility_regime": mcs_row[1] if mcs_row else None,
        "event_risk": mcs_row[2] if mcs_row else None,
        "vix_value": float(vsnap_5m[2]) if (vsnap_5m and vsnap_5m[2] is not None) else None,
        "realized_volatility": float(vsnap_5m[3]) if (vsnap_5m and vsnap_5m[3] is not None) else None,
    } if (mcs_row or vsnap_5m) else None

    vix_pct_5m: float | None = float(vsnap_5m[4]) if (vsnap_5m and vsnap_5m[4] is not None) else None

    rv_1h, rv_1h_av = _latest_rv(db, timeframe="1h", vol_version=vol_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    rv_1d, rv_1d_av = _latest_rv(db, timeframe="1d", vol_version=vol_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)

    # Structure
    s_5m = _latest_structure_row(db, instrument_id=inst.id, timeframe="5m", structure_version=struct_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    s_15m = _latest_structure_row(db, instrument_id=inst.id, timeframe="15m", structure_version=struct_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    s_1h = _latest_structure_row(db, instrument_id=inst.id, timeframe="1h", structure_version=struct_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)
    s_1d = _latest_structure_row(db, instrument_id=inst.id, timeframe="1d", structure_version=struct_ver, avail_bound=avail_bound, candle_close_bound=candle_close_bound)

    # Patterns & Setups (matching point_in_time.py exact 30m/4h/2h windows & expiration filters)
    if live_upstream_mode:
        cpats = [
            {"confirmed_at": r[0], "direction": r[1], "expired_at": None, "invalidated_at": r[2]}
            for r in db.execute(
                select(DetectedPattern.confirmed_at, DetectedPattern.direction, DetectedPattern.invalidated_at)
                .where(
                    DetectedPattern.instrument_id == inst.id,
                    DetectedPattern.timeframe.in_(["5m", "15m"]),
                    DetectedPattern.pattern_version == pat_ver,
                    DetectedPattern.confirmed_at.is_not(None),
                    DetectedPattern.available_at <= avail_bound,
                    DetectedPattern.confirmed_at <= candle_close_bound,
                    DetectedPattern.confirmed_at > candle_close_bound - timedelta(minutes=30),
                )
                .order_by(DetectedPattern.confirmed_at.asc())
            ).all()
        ]
        cp_raw = list(
            db.execute(
                select(
                    DetectedChartPattern.id,
                    DetectedChartPattern.confirmed_at,
                    DetectedChartPattern.breakout_direction,
                    DetectedChartPattern.geometry_score,
                    DetectedChartPattern.invalidation_level,
                )
                .where(
                    DetectedChartPattern.instrument_id == inst.id,
                    DetectedChartPattern.timeframe.in_(("15m", "1h")),
                    DetectedChartPattern.pattern_version == cp_ver,
                    DetectedChartPattern.confirmed_at.is_not(None),
                    DetectedChartPattern.available_at <= avail_bound,
                    DetectedChartPattern.confirmed_at <= candle_close_bound,
                    DetectedChartPattern.confirmed_at > candle_close_bound - timedelta(hours=4),
                    (DetectedChartPattern.expired_at.is_(None) | (DetectedChartPattern.expired_at > candle_close_bound)),
                    (DetectedChartPattern.invalidated_at.is_(None) | (DetectedChartPattern.invalidated_at > candle_close_bound)),
                )
                .order_by(DetectedChartPattern.confirmed_at.asc())
            ).all()
        )
        cp_ids = [r[0] for r in cp_raw]
        retest_map: dict[int, datetime] = {}
        if cp_ids:
            for cid, av_dt in db.execute(
                select(ChartPatternLifecycleEvent.chart_pattern_id, ChartPatternLifecycleEvent.available_at)
                .where(
                    ChartPatternLifecycleEvent.chart_pattern_id.in_(cp_ids),
                    (
                        (ChartPatternLifecycleEvent.event_type == "RETEST_CONFIRMED")
                        | (ChartPatternLifecycleEvent.new_status == "RETEST_CONFIRMED")
                    ),
                    ChartPatternLifecycleEvent.available_at <= avail_bound,
                )
                .order_by(ChartPatternLifecycleEvent.available_at.asc())
            ).all():
                retest_map.setdefault(int(cid), av_dt)
        ch_pats = [
            {
                "confirmed_at": r[1],
                "breakout_direction": r[2],
                "retest_confirmed_at": retest_map.get(int(r[0])),
                "geometry_score": r[3],
                "invalidation_level": r[4],
            }
            for r in cp_raw
        ]
        st_rows = [
            {"confirmed_at": r[0], "setup_name": r[1], "direction": r[2], "available_at": r[3]}
            for r in db.execute(
                select(
                    DetectedSetup.confirmed_at,
                    DetectedSetup.setup_name,
                    DetectedSetup.direction,
                    DetectedSetup.available_at,
                )
                .where(
                    DetectedSetup.instrument_id == inst.id,
                    DetectedSetup.timeframe == "15m",
                    DetectedSetup.setup_version == setup_ver,
                    DetectedSetup.confirmed_at.is_not(None),
                    DetectedSetup.data_quality == "VALID",
                    DetectedSetup.available_at <= avail_bound,
                    DetectedSetup.confirmed_at <= candle_close_bound,
                    DetectedSetup.confirmed_at > candle_close_bound - timedelta(hours=2),
                    (DetectedSetup.expired_at.is_(None) | (DetectedSetup.expired_at > candle_close_bound)),
                    (DetectedSetup.invalidated_at.is_(None) | (DetectedSetup.invalidated_at > candle_close_bound)),
                )
                .order_by(DetectedSetup.confirmed_at.asc())
            ).all()
        ]
    else:
        cand_avail_col = func.greatest(DetectedPattern.available_at, DetectedPattern.confirmed_at)
        cpats = [
            {"confirmed_at": r[0], "direction": r[1], "expired_at": None, "invalidated_at": r[2]}
            for r in db.execute(
                select(cand_avail_col, DetectedPattern.direction, DetectedPattern.invalidated_at)
                .where(
                    DetectedPattern.instrument_id == inst.id,
                    DetectedPattern.timeframe.in_(["5m", "15m"]),
                    DetectedPattern.pattern_version == pat_ver,
                    DetectedPattern.confirmed_at.is_not(None),
                    cand_avail_col <= as_of,
                    cand_avail_col > as_of - timedelta(minutes=30),
                )
                .order_by(cand_avail_col.asc())
            ).all()
        ]
        cp_avail_col = func.greatest(DetectedChartPattern.available_at, DetectedChartPattern.confirmed_at)
        cp_raw = list(
            db.execute(
                select(
                    DetectedChartPattern.id,
                    cp_avail_col,
                    DetectedChartPattern.breakout_direction,
                    DetectedChartPattern.geometry_score,
                    DetectedChartPattern.invalidation_level,
                )
                .where(
                    DetectedChartPattern.instrument_id == inst.id,
                    DetectedChartPattern.timeframe.in_(("15m", "1h")),
                    DetectedChartPattern.pattern_version == cp_ver,
                    DetectedChartPattern.confirmed_at.is_not(None),
                    cp_avail_col <= as_of,
                    cp_avail_col > as_of - timedelta(hours=4),
                    (DetectedChartPattern.expired_at.is_(None) | (DetectedChartPattern.expired_at > as_of)),
                    (DetectedChartPattern.invalidated_at.is_(None) | (DetectedChartPattern.invalidated_at > as_of)),
                )
                .order_by(cp_avail_col.asc())
            ).all()
        )
        cp_ids = [r[0] for r in cp_raw]
        retest_map = {}
        if cp_ids:
            for cid, av_dt in db.execute(
                select(ChartPatternLifecycleEvent.chart_pattern_id, ChartPatternLifecycleEvent.available_at)
                .where(
                    ChartPatternLifecycleEvent.chart_pattern_id.in_(cp_ids),
                    (
                        (ChartPatternLifecycleEvent.event_type == "RETEST_CONFIRMED")
                        | (ChartPatternLifecycleEvent.new_status == "RETEST_CONFIRMED")
                    ),
                    ChartPatternLifecycleEvent.available_at <= as_of,
                )
                .order_by(ChartPatternLifecycleEvent.available_at.asc())
            ).all():
                retest_map.setdefault(int(cid), av_dt)
        ch_pats = [
            {
                "confirmed_at": r[1],
                "breakout_direction": r[2],
                "retest_confirmed_at": retest_map.get(int(r[0])),
                "geometry_score": r[3],
                "invalidation_level": r[4],
            }
            for r in cp_raw
        ]
        st_avail_col = func.greatest(DetectedSetup.available_at, DetectedSetup.confirmed_at)
        st_rows = [
            {"confirmed_at": r[0], "setup_name": r[1], "direction": r[2], "available_at": r[0]}
            for r in db.execute(
                select(st_avail_col, DetectedSetup.setup_name, DetectedSetup.direction)
                .where(
                    DetectedSetup.instrument_id == inst.id,
                    DetectedSetup.timeframe == "15m",
                    DetectedSetup.setup_version == setup_ver,
                    DetectedSetup.confirmed_at.is_not(None),
                    DetectedSetup.data_quality == "VALID",
                    st_avail_col <= as_of,
                    st_avail_col > as_of - timedelta(hours=2),
                    (DetectedSetup.expired_at.is_(None) | (DetectedSetup.expired_at > as_of)),
                    (DetectedSetup.invalidated_at.is_(None) | (DetectedSetup.invalidated_at > as_of)),
                )
                .order_by(st_avail_col.asc())
            ).all()
        ]

    # Combine all 99 baseline features using the exact Phase 11 extractors
    raw_feats: dict[str, Any] = {}
    raw_feats.update(extract_price_features(bars, idx, sess_open, sess_high, sess_low, gap_pct))
    raw_feats.update(extract_technical_features(f_5m, f_15m, f_1h, f_1d, bar.close))
    raw_feats.update(extract_volatility_features(f_5m, m_ctx, vix_pct_5m, rv_1h, rv_1d, bar.close))
    raw_feats.update(
        extract_structure_features(
            s_5m,
            s_15m["structure_state"] if s_15m else None,
            s_1h["structure_state"] if s_1h else None,
            s_1d["structure_state"] if s_1d else None,
            f_5m,
            bar.close,
        )
    )
    raw_feats.update(extract_pattern_features(cpats, ch_pats, as_of, bar.close))
    raw_feats.update(extract_setup_features(st_rows))
    raw_feats.update(extract_session_features(bar, f_5m))

    source_avails = [
        avail,
        f_5m["_available_at"],
        f_15m["_available_at"],
        f_1h["_available_at"],
        f_1d["_available_at"],
    ]
    if m_ctx and m_ctx.get("as_of"):
        source_avails.append(m_ctx["as_of"])
    if rv_1h_av:
        source_avails.append(rv_1h_av)
    if rv_1d_av:
        source_avails.append(rv_1d_av)
    max_src_dt = max(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc) for dt in source_avails)
    if max_src_dt > eval_time:
        return {
            "status": "FAILED_CLOSED",
            "reason": "MAX_SOURCE_AVAILABILITY_VIOLATION",
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": max(avail, max_src_dt).isoformat(),
            "max_source_available_at": max_src_dt.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": 0,
        }

    # Never backdate feature availability to candle_close if upstream sources finished later
    actual_feat_avail = max(avail, max_src_dt)

    canonical_order = _load_canonical_99_feature_order()
    reg = build_feature_registry(
        include_derivatives=False,
        include_directional=False,
        schema_version=cfg.feature_schema_version,
    )
    required_set = {f.feature_name for f in reg if f.required}

    vec: dict[str, float | None] = {}
    missing_required: list[str] = []
    optional_missing: list[str] = []
    for col in canonical_order:
        val = raw_feats.get(col)
        if val is None or (isinstance(val, float) and math.isnan(val)):
            if col in required_set:
                missing_required.append(col)
            else:
                optional_missing.append(col)
                vec[col] = None
            continue
        fval = float(val)
        if not math.isfinite(fval):
            if col in required_set:
                missing_required.append(col)
            else:
                optional_missing.append(col)
                vec[col] = None
            continue
        vec[col] = fval

    if missing_required:
        return {
            "status": "FAILED_CLOSED",
            "reason": f"MISSING_OR_NON_FINITE_REQUIRED_FEATURES:{len(missing_required)}",
            "missing_features": missing_required[:10],
            "optional_missing_count": len(optional_missing),
            "decision_timestamp": latest.timestamp.isoformat(),
            "available_at": actual_feat_avail.isoformat(),
            "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
            "feature_count": len([v for v in vec.values() if v is not None]),
        }

    # Persist actual canonical 99-feature vector & provenance when in live mode
    if live_upstream_mode:
        db.execute(
            pg_insert(MarketFeature)
            .values(
                instrument_id=inst.id,
                timeframe="5m",
                timestamp=latest.timestamp,
                candle_close_time=latest.timestamp + timedelta(minutes=5),
                available_at=actual_feat_avail,
                feature_version="CANONICAL_99_LIVE_V1",
                source_dataset_version=ONLINE_FEATURE_SOURCE_IDENTITY,
                quality_status="VALID",
                features_json=vec,
                unavailable_features=optional_missing,
            )
            .on_conflict_do_nothing(constraint="uq_market_features_inst_tf_ts_ver")
        )
        db.commit()

    return {
        "status": "READY",
        "dataset_identity": ONLINE_FEATURE_SOURCE_IDENTITY,
        "decision_timestamp": latest.timestamp.isoformat(),
        "available_at": actual_feat_avail.isoformat(),
        "max_source_available_at": max_src_dt.isoformat(),
        "feature_count": len(vec),
        "optional_missing_count": len(optional_missing),
        "optional_missing_features": optional_missing,
        "feature_order": canonical_order,
        "feature_vector": vec,
    }


__all__ = ["ONLINE_FEATURE_SOURCE_IDENTITY", "compute_incremental_live_features"]
