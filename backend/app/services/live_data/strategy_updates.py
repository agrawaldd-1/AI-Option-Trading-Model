from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.chart_patterns import DetectedChartPattern
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot
from app.models.patterns import DetectedPattern
from app.models.phase9_intelligence import MarketContextSnapshot
from app.models.setups import DetectedSetup
from app.models.strategies import StrategyDecisionLedger
from app.services.live_data.feature_updates import compute_incremental_live_features
from app.services.live_data.upstream_pipeline import (
    LIVE_UPSTREAM_CP_VERSION,
    LIVE_UPSTREAM_FEATURE_VERSION,
    LIVE_UPSTREAM_PATTERN_VERSION,
    LIVE_UPSTREAM_SETUP_VERSION,
    LIVE_UPSTREAM_STRUCT_VERSION,
    LIVE_UPSTREAM_VOL_VERSION,
    _candle_close_time,
)
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.strategies.configuration import load_strategies_config
from app.services.strategies.engine import scan_strategy_signals
from app.services.strategies.schemas import DecisionLedgerRecord

ONLINE_STRATEGY_DATASET_IDENTITY = "ONLINE_LIVE_STRATEGY_V1"


def _evaluate_original_strategy_window(
    db: Session,
    *,
    inst: Instrument,
    target_ts: datetime,
    eval_time: datetime,
    live_upstream_mode: bool = False,
    warmup_bars: int = 120,
) -> tuple[DecisionLedgerRecord | None, datetime | None]:
    """
    Run the original `SPOT_RESEARCH_BASELINE v1.0.3` 9-strategy engine (`scan_strategy_signals`)
    on a strictly causal window ending at `target_ts`.
    When `live_upstream_mode=True`, consumes genuine live upstream versions
    (`ONLINE_LIVE_FEATURES_V1`, `1.0.1-live`, `1.0.0-live`) available by `eval_time`
    with bar close <= `target_ts + 5m`, without silently substituting historical versions.
    """
    cfg = load_strategies_config()
    target_close = target_ts + timedelta(minutes=5)
    avail_bound = eval_time if live_upstream_mode else min(target_close, eval_time)
    cutoff_close = avail_bound

    feat_ver = LIVE_UPSTREAM_FEATURE_VERSION if live_upstream_mode else cfg.source_versions.features
    struct_ver = LIVE_UPSTREAM_STRUCT_VERSION if live_upstream_mode else cfg.source_versions.market_structure
    setup_ver = LIVE_UPSTREAM_SETUP_VERSION if live_upstream_mode else cfg.source_versions.intraday_setups
    cp_ver = LIVE_UPSTREAM_CP_VERSION if live_upstream_mode else cfg.source_versions.chart_patterns
    pat_ver = LIVE_UPSTREAM_PATTERN_VERSION if live_upstream_mode else cfg.source_versions.candlestick_patterns
    vol_ver = LIVE_UPSTREAM_VOL_VERSION if live_upstream_mode else cfg.source_versions.volatility

    used_avails: list[datetime] = []

    def _track(dt: datetime | None) -> None:
        if dt is not None:
            used_avails.append(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))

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
                MarketCandle.timestamp <= target_ts,
                or_(MarketCandle.available_at.is_(None), MarketCandle.available_at <= eval_time),
            )
            .order_by(MarketCandle.timestamp.desc())
            .limit(warmup_bars)
        ).all()
    )
    if not c_rows:
        return None, None

    bars_5m: list[CandleBar] = []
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
            bars_5m.append(b)
    if not bars_5m or bars_5m[-1].timestamp != target_ts:
        return None, None

    min_ts = bars_5m[0].timestamp - timedelta(days=30)

    def _feat_lk(tf: str):
        conds = [
            MarketFeature.instrument_id == inst.id,
            MarketFeature.timeframe == tf,
            MarketFeature.feature_version == feat_ver,
            MarketFeature.available_at <= avail_bound,
            MarketFeature.timestamp >= min_ts,
        ]
        if live_upstream_mode:
            conds.append(MarketFeature.candle_close_time <= target_close)
            order_cols = (MarketFeature.candle_close_time.asc(), MarketFeature.available_at.asc())
        else:
            order_cols = (MarketFeature.available_at.asc(),)
        rows = list(
            db.execute(
                select(
                    MarketFeature.available_at,
                    MarketFeature.candle_close_time,
                    MarketFeature.timestamp,
                    MarketFeature.quality_status,
                    MarketFeature.source_dataset_version,
                    MarketFeature.features_json,
                )
                .where(*conds)
                .order_by(*order_cols)
            ).all()
        )
        av = [r[1] if live_upstream_mode else r[0] for r in rows]
        vals = [
            {
                "_available_at": r[1] if live_upstream_mode else r[0],
                "_actual_available_at": r[0],
                "_candle_close_time": r[1],
                "_timestamp": r[2],
                "_quality_status": r[3],
                "_source_dataset_version": r[4],
                **(r[5] or {}),
            }
            for r in rows
        ]

        def _lookup(ts: datetime) -> dict[str, Any] | None:
            idx = bisect_right(av, ts) - 1
            if idx < 0:
                return None
            _track(vals[idx]["_actual_available_at"])
            return vals[idx]

        return _lookup

    def _struct_lk(tf: str):
        conds = [
            StructureStateSnapshot.instrument_id == inst.id,
            StructureStateSnapshot.timeframe == tf,
            StructureStateSnapshot.structure_version == struct_ver,
            StructureStateSnapshot.available_at <= avail_bound,
            StructureStateSnapshot.timestamp >= min_ts,
        ]
        if live_upstream_mode:
            conds.append(StructureStateSnapshot.timestamp <= target_close)
            order_cols = (StructureStateSnapshot.timestamp.asc(), StructureStateSnapshot.available_at.asc())
        else:
            order_cols = (StructureStateSnapshot.available_at.asc(),)
        rows = list(
            db.execute(
                select(
                    StructureStateSnapshot.available_at,
                    StructureStateSnapshot.timestamp,
                    StructureStateSnapshot.structure_state,
                )
                .where(*conds)
                .order_by(*order_cols)
            ).all()
        )
        filtered = [r for r in rows if (not live_upstream_mode or _candle_close_time(r[1], tf) <= target_close)]
        av = [_candle_close_time(r[1], tf) if live_upstream_mode else r[0] for r in filtered]
        actual_av = [r[0] for r in filtered]
        trends = [r[2] for r in filtered]

        def _lookup(ts: datetime) -> str:
            idx = bisect_right(av, ts) - 1
            if idx < 0:
                return "UNKNOWN"
            _track(actual_av[idx])
            return str(trends[idx])

        return _lookup

    if live_upstream_mode:
        setup_rows = list(
            db.execute(
                select(
                    DetectedSetup.id,
                    DetectedSetup.confirmed_at,
                    DetectedSetup.confirmed_at,
                    DetectedSetup.available_at,
                    DetectedSetup.setup_name,
                    DetectedSetup.direction,
                    DetectedSetup.data_quality,
                    DetectedSetup.invalidation_level,
                    DetectedSetup.expired_at,
                    DetectedSetup.invalidated_at,
                )
                .where(
                    DetectedSetup.instrument_id == inst.id,
                    DetectedSetup.timeframe == cfg.setup_timeframe,
                    DetectedSetup.setup_version == setup_ver,
                    DetectedSetup.confirmed_at.is_not(None),
                    DetectedSetup.data_quality == "VALID",
                    DetectedSetup.available_at <= avail_bound,
                    DetectedSetup.confirmed_at <= target_close,
                    DetectedSetup.confirmed_at >= min_ts,
                )
                .order_by(DetectedSetup.confirmed_at.asc())
            ).all()
        )
    else:
        avail_col = func.greatest(DetectedSetup.available_at, DetectedSetup.confirmed_at)
        setup_rows = list(
            db.execute(
                select(
                    DetectedSetup.id,
                    avail_col,
                    DetectedSetup.confirmed_at,
                    DetectedSetup.available_at,
                    DetectedSetup.setup_name,
                    DetectedSetup.direction,
                    DetectedSetup.data_quality,
                    DetectedSetup.invalidation_level,
                    DetectedSetup.expired_at,
                    DetectedSetup.invalidated_at,
                )
                .where(
                    DetectedSetup.instrument_id == inst.id,
                    DetectedSetup.timeframe == cfg.setup_timeframe,
                    DetectedSetup.setup_version == setup_ver,
                    DetectedSetup.confirmed_at.is_not(None),
                    DetectedSetup.data_quality == "VALID",
                    avail_col <= cutoff_close,
                    avail_col >= min_ts,
                )
                .order_by(avail_col.asc())
            ).all()
        )
    setup_av = [r[1] for r in setup_rows]
    setup_objs = [
        {
            "id": r[0],
            "confirmation_available_at": r[1],
            "confirmed_at": r[2],
            "available_at": r[3],
            "setup_type": r[4],
            "direction": r[5],
            "quality_score": 0.75 if r[6] == "VALID" else 0.5,
            "invalidation_level": r[7],
            "expired_at": r[8],
            "invalidated_at": r[9],
            "timeframe": cfg.setup_timeframe,
            "status": "CONFIRMED",
        }
        for r in setup_rows
    ]

    def _setups_fn(ts: datetime) -> list[dict[str, Any]]:
        end_i = bisect_right(setup_av, ts)
        start_i = bisect_right(setup_av, ts - timedelta(hours=2))
        out = [
            s
            for s in setup_objs[start_i:end_i]
            if (s["expired_at"] is None or s["expired_at"] > ts)
            and (s["invalidated_at"] is None or s["invalidated_at"] > ts)
        ]
        for s in out:
            _track(s["available_at"])
        return out

    cp_conds = [
        DetectedChartPattern.instrument_id == inst.id,
        DetectedChartPattern.timeframe.in_((cfg.setup_timeframe, cfg.htf_bias_timeframe)),
        DetectedChartPattern.pattern_version == cp_ver,
        DetectedChartPattern.confirmed_at.is_not(None),
        DetectedChartPattern.confirmed_at <= (target_close if live_upstream_mode else cutoff_close),
        DetectedChartPattern.confirmed_at >= min_ts,
    ]
    if live_upstream_mode:
        cp_conds.append(DetectedChartPattern.available_at <= avail_bound)
    cp_rows = list(
        db.execute(
            select(
                DetectedChartPattern.pattern_uid,
                DetectedChartPattern.confirmed_at,
                DetectedChartPattern.pattern_type,
                DetectedChartPattern.breakout_direction,
                DetectedChartPattern.geometry_score,
                DetectedChartPattern.invalidation_level,
                DetectedChartPattern.expired_at,
                DetectedChartPattern.invalidated_at,
                DetectedChartPattern.timeframe,
                DetectedChartPattern.available_at,
            )
            .where(*cp_conds)
            .order_by(DetectedChartPattern.confirmed_at.asc())
        ).all()
    )
    cp_av = [r[1] for r in cp_rows]
    cp_objs = [
        {
            "pattern_uid": r[0],
            "confirmed_at": r[1],
            "pattern_type": r[2],
            "breakout_direction": r[3],
            "geometry_score": r[4],
            "invalidation_level": r[5],
            "expired_at": r[6],
            "invalidated_at": r[7],
            "timeframe": r[8],
            "available_at": r[9],
            "status": "CONFIRMED",
        }
        for r in cp_rows
    ]

    def _chart_pats_fn(ts: datetime) -> list[dict[str, Any]]:
        end_i = bisect_right(cp_av, ts)
        start_i = bisect_right(cp_av, ts - timedelta(hours=4))
        out = [
            p
            for p in cp_objs[start_i:end_i]
            if (p["expired_at"] is None or p["expired_at"] > ts)
            and (p["invalidated_at"] is None or p["invalidated_at"] > ts)
        ]
        for p in out:
            _track(p["available_at"])
        return out

    cand_conds = [
        DetectedPattern.instrument_id == inst.id,
        DetectedPattern.timeframe == cfg.primary_timeframe,
        DetectedPattern.pattern_version == pat_ver,
        DetectedPattern.confirmed_at.is_not(None),
        DetectedPattern.confirmed_at <= (target_close if live_upstream_mode else cutoff_close),
        DetectedPattern.confirmed_at >= min_ts,
    ]
    if live_upstream_mode:
        cand_conds.append(DetectedPattern.available_at <= avail_bound)
    cand_rows = list(
        db.execute(
            select(
                DetectedPattern.confirmed_at,
                DetectedPattern.pattern_name,
                DetectedPattern.direction,
                DetectedPattern.available_at,
            )
            .where(*cand_conds)
            .order_by(DetectedPattern.confirmed_at.asc())
        ).all()
    )
    cand_av = [r[0] for r in cand_rows]
    cand_objs = [
        {
            "pattern_name": r[1],
            "direction": r[2],
            "confirmation_status": "CONFIRMED",
            "available_at": r[3],
        }
        for r in cand_rows
    ]

    def _cand_5m_fn(ts: datetime) -> list[dict[str, Any]]:
        end_i = bisect_right(cand_av, ts)
        start_i = bisect_right(cand_av, ts - timedelta(minutes=15))
        out = cand_objs[start_i:end_i]
        for p in out:
            _track(p["available_at"])
        return out

    mcs_rows = list(
        db.execute(
            select(
                MarketContextSnapshot.as_of,
                MarketContextSnapshot.volatility_regime,
                MarketContextSnapshot.event_risk,
                MarketContextSnapshot.data_quality,
                MarketContextSnapshot.freshness_metadata_json,
            )
            .where(
                MarketContextSnapshot.underlying == "NIFTY",
                MarketContextSnapshot.timeframe == cfg.primary_timeframe,
                MarketContextSnapshot.configuration_version == vol_ver,
                MarketContextSnapshot.as_of <= avail_bound,
                MarketContextSnapshot.as_of >= min_ts,
            )
            .order_by(MarketContextSnapshot.as_of.asc())
        ).all()
    )
    mcs_pairs: list[tuple[datetime, dict[str, Any]]] = []
    for r in mcs_rows:
        if live_upstream_mode:
            fmeta = r[4] or {}
            m_close_raw = fmeta.get("candle_close_time")
            m_ts_raw = fmeta.get("candle_timestamp")
            if m_close_raw:
                bar_close_dt = datetime.fromisoformat(str(m_close_raw))
            elif m_ts_raw:
                bar_close_dt = _candle_close_time(datetime.fromisoformat(str(m_ts_raw)), cfg.primary_timeframe)
            else:
                bar_close_dt = r[0]
            if bar_close_dt.tzinfo is None:
                bar_close_dt = bar_close_dt.replace(tzinfo=timezone.utc)
            if bar_close_dt > target_close:
                continue
            mcs_pairs.append(
                (
                    bar_close_dt,
                    {
                        "as_of": bar_close_dt,
                        "_actual_available_at": r[0],
                        "volatility_regime": r[1],
                        "event_risk": r[2],
                        "data_quality": r[3],
                    },
                )
            )
        else:
            mcs_pairs.append(
                (
                    r[0],
                    {
                        "as_of": r[0],
                        "_actual_available_at": r[0],
                        "volatility_regime": r[1],
                        "event_risk": r[2],
                        "data_quality": r[3],
                    },
                )
            )
    mcs_pairs.sort(key=lambda x: x[0])
    mcs_av = [p[0] for p in mcs_pairs]
    mcs_objs = [p[1] for p in mcs_pairs]

    def _mcs_fn(ts: datetime) -> dict[str, Any] | None:
        idx = bisect_right(mcs_av, ts) - 1
        if idx < 0:
            return None
        _track(mcs_objs[idx]["_actual_available_at"])
        return mcs_objs[idx]

    ledger: list[DecisionLedgerRecord] = []
    scan_strategy_signals(
        bars_5m=bars_5m,
        config=cfg,
        daily_features_fn=_feat_lk(cfg.daily_trend_timeframe),
        htf_features_fn=_feat_lk(cfg.htf_bias_timeframe),
        features_5m_fn=_feat_lk(cfg.primary_timeframe),
        daily_structure_fn=_struct_lk(cfg.daily_trend_timeframe),
        htf_structure_fn=_struct_lk(cfg.htf_bias_timeframe),
        setups_fn=_setups_fn,
        chart_patterns_fn=_chart_pats_fn,
        candlestick_5m_fn=_cand_5m_fn,
        market_context_fn=_mcs_fn,
        derivatives_context_fn=None,
        research_profile="SPOT_RESEARCH_BASELINE",
        dataset_version=ONLINE_STRATEGY_DATASET_IDENTITY,
        record_no_trade_on_bars=True,
        ledger_out=ledger,
    )
    max_src = max(used_avails) if used_avails else None
    return (ledger[-1] if ledger else None), max_src


def evaluate_live_strategy_on_completed_candle(
    db: Session,
    *,
    horizon_minutes: int = 15,
    max_staleness_seconds: float = 900.0,
    candle_timestamp: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    live_upstream_mode: bool = False,
    persist_ledger: bool = True,
    bypass_safety_gate_for_test: bool = False,
) -> dict[str, Any]:
    """
    Evaluate all 9 original strategies (`SPOT_RESEARCH_BASELINE v1.0.3`) on a
    completed 5m candle and persist an isolated `StrategyDecisionLedger` record
    (`ONLINE_LIVE_STRATEGY_V1`). Never fabricates strategy context.
    """
    if not bypass_safety_gate_for_test and not get_settings().LIVE_PIPELINE_INFERENCE_ENABLED:
        return {
            "status": "DISABLED_BY_SAFETY_LOCK",
            "reason": "LIVE_PIPELINE_INFERENCE_ENABLED is false until causal parity is verified.",
            "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
            "execution_authorized": False,
        }

    feat_res = compute_incremental_live_features(
        db,
        horizon_minutes=horizon_minutes,
        max_staleness_seconds=max_staleness_seconds,
        candle_timestamp=candle_timestamp,
        as_of_timestamp=as_of_timestamp,
        live_upstream_mode=live_upstream_mode,
        bypass_safety_gate_for_test=bypass_safety_gate_for_test,
    )
    if feat_res.get("status") != "READY":
        return {
            "status": "FAILED_CLOSED",
            "reason": feat_res.get("reason", "UPSTREAM_FEATURES_NOT_READY"),
            "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
            "decision_timestamp": feat_res.get("decision_timestamp"),
            "execution_authorized": False,
        }

    dec_ts = datetime.fromisoformat(feat_res["decision_timestamp"])
    avail_ts = datetime.fromisoformat(feat_res["available_at"])
    eval_time = as_of_timestamp or datetime.now(timezone.utc)
    if eval_time.tzinfo is None:
        eval_time = eval_time.replace(tzinfo=timezone.utc)

    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one()
    rec, max_src_avail = _evaluate_original_strategy_window(
        db,
        inst=inst,
        target_ts=dec_ts,
        eval_time=eval_time,
        live_upstream_mode=live_upstream_mode,
    )
    if rec is None:
        return {
            "status": "FAILED_CLOSED",
            "reason": "STRATEGY_WINDOW_EVALUATION_UNAVAILABLE",
            "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
            "decision_timestamp": dec_ts.isoformat(),
            "execution_authorized": False,
        }

    actual_avail = max(avail_ts, max_src_avail) if max_src_avail is not None else avail_ts

    if persist_ledger:
        stmt = (
            pg_insert(StrategyDecisionLedger)
            .values(
                underlying="NIFTY",
                timeframe="5m",
                research_profile=ONLINE_STRATEGY_DATASET_IDENTITY,
                strategy_version="1.0.3",
                dataset_version=ONLINE_STRATEGY_DATASET_IDENTITY,
                decision_timestamp=rec.decision_timestamp,
                available_at=actual_avail,
                decision=rec.decision,
                strategy_name=rec.strategy_name,
                source_episode_key=rec.source_episode_key,
                rejection_reasons_json=rec.rejection_reasons,
                daily_trend=rec.daily_trend,
                htf_bias=rec.htf_bias,
                volatility_regime=rec.volatility_regime,
                confidence_probability=None,
                execution_authorized=False,
            )
            .on_conflict_do_nothing(constraint="uq_strat_ledger_ts")
        )
        db.execute(stmt)
        db.commit()

    return {
        "status": "READY",
        "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
        "strategy_version": "1.0.3",
        "decision_timestamp": rec.decision_timestamp.isoformat(),
        "available_at": actual_avail.isoformat(),
        "actual_available_at": actual_avail.isoformat(),
        "decision": rec.decision,
        "strategy_name": rec.strategy_name,
        "source_episode_key": rec.source_episode_key,
        "rejection_reasons": rec.rejection_reasons,
        "daily_trend": rec.daily_trend,
        "htf_bias": rec.htf_bias,
        "volatility_regime": rec.volatility_regime,
        "feature_count": feat_res["feature_count"],
        "feature_vector": feat_res["feature_vector"],
        "execution_authorized": False,
    }


__all__ = ["ONLINE_STRATEGY_DATASET_IDENTITY", "evaluate_live_strategy_on_completed_candle"]
