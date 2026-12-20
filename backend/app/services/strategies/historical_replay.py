import hashlib
import resource
import time
import uuid
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.chart_patterns import DetectedChartPattern
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot
from app.models.options_analysis import OptionChainAnalysis
from app.models.patterns import DetectedPattern
from app.models.phase9_intelligence import MarketContextSnapshot
from app.models.setups import DetectedSetup
from app.models.strategies import (
    StrategyComputationJob,
    StrategyDecisionLedger,
    StrategyDefinitionModel,
    StrategyQualityReport,
    StrategySignal,
    StrategySignalLifecycleEvent,
)
from app.services.patterns.geometry import IST, CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.strategies.configuration import StrategiesConfig, load_strategies_config
from app.services.strategies.engine import scan_strategy_signals
from app.services.strategies.quality import audit_strategy_quality
from app.services.strategies.registry import STRATEGY_REGISTRY
from app.services.strategies.schemas import DecisionLedgerRecord


class ConcurrentStrategyJobError(Exception):
    """Raised when an identical Phase 10 strategy replay job is already RUNNING."""


class StrategyReplayCancelled(Exception):
    """Raised when a running Phase 10 strategy replay job is cancelled."""


def _load_5m_bars(db: Session, instrument_id: int) -> list[CandleBar]:
    rows = list(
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
                MarketCandle.instrument_id == instrument_id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
            )
            .order_by(MarketCandle.timestamp.asc())
        ).all()
    )
    out: list[CandleBar] = []
    for r in rows:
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
            out.append(b)
    return out


def _latest_ds(db: Session, stmt) -> str | None:
    return db.execute(stmt).scalar_one_or_none()


def run_strategy_historical_replay(
    db: Session,
    underlying: str = "NIFTY",
    research_profile: str = "SPOT_RESEARCH_BASELINE",
    config: StrategiesConfig | None = None,
    batch_size: int = 1000,
) -> StrategyComputationJob:
    """
    Run strictly causal Phase 10.1 Rule-Based Strategy Replay over NIFTY 5M bars,
    pinning every upstream Phase 4–9.1 dataset identity separately by module & timeframe.
    """
    cfg = config or load_strategies_config()
    if research_profile == "LIVE_EXECUTION_REQUIRED":
        raise ValueError("LIVE_EXECUTION_REQUIRED profile is unavailable while FYERS live integration is deferred.")

    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    if inst is None:
        raise ValueError("NSE:NIFTY50-INDEX instrument not found.")

    # Sync strategy definitions
    for d in STRATEGY_REGISTRY.list_definitions():
        name = d["strategy_name"]
        rule = cfg.strategies.get(name)
        db.execute(
            pg_insert(StrategyDefinitionModel)
            .values(
                strategy_name=name,
                category=d["category"],
                description=d["description"],
                version=cfg.version,
                configuration_json=rule.model_dump(mode="json") if rule else {},
                configuration_hash=cfg.config_hash,
                enabled=rule.enabled if rule else True,
            )
            .on_conflict_do_nothing(constraint="uq_strat_def_ver_hash")
        )
    db.commit()

    job = StrategyComputationJob(
        batch_id=str(uuid.uuid4()),
        underlying=underlying,
        strategy_version=cfg.version,
        research_profile=research_profile,
        job_status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    try:
        db.commit()
        db.refresh(job)
    except IntegrityError as exc:
        db.rollback()
        raise ConcurrentStrategyJobError(
            f"Strategy replay already RUNNING for underlying={underlying}, version={cfg.version}, profile={research_profile}."
        ) from exc

    t0 = time.perf_counter()

    def _is_cancelled() -> bool:
        st = db.execute(
            select(StrategyComputationJob.job_status).where(StrategyComputationJob.id == job.id)
        ).scalar_one_or_none()
        return st == "CANCELLED"

    try:
        bars_5m = _load_5m_bars(db, inst.id)

        # Pin every upstream dataset identity separately by module & timeframe
        feat_1d_ds = _latest_ds(
            db,
            select(MarketFeature.source_dataset_version)
            .where(MarketFeature.instrument_id == inst.id, MarketFeature.timeframe == cfg.daily_trend_timeframe, MarketFeature.feature_version == cfg.source_versions.features)
            .order_by(MarketFeature.id.desc()).limit(1),
        )
        feat_1h_sources = list(
            db.execute(
                select(MarketFeature.source_dataset_version, func.count(MarketFeature.id))
                .where(
                    MarketFeature.instrument_id == inst.id,
                    MarketFeature.timeframe == cfg.htf_bias_timeframe,
                    MarketFeature.feature_version == cfg.source_versions.features,
                )
                .group_by(MarketFeature.source_dataset_version)
            ).all()
        )
        feat_1h_counts = {str(r[0]): int(r[1]) for r in feat_1h_sources}
        feat_5m_ds = _latest_ds(
            db,
            select(MarketFeature.source_dataset_version)
            .where(MarketFeature.instrument_id == inst.id, MarketFeature.timeframe == cfg.primary_timeframe, MarketFeature.feature_version == cfg.source_versions.features)
            .order_by(MarketFeature.id.desc()).limit(1),
        )
        struct_1d_ds = _latest_ds(
            db,
            select(StructureStateSnapshot.dataset_version)
            .where(StructureStateSnapshot.instrument_id == inst.id, StructureStateSnapshot.timeframe == cfg.daily_trend_timeframe, StructureStateSnapshot.structure_version == cfg.source_versions.market_structure)
            .order_by(StructureStateSnapshot.id.desc()).limit(1),
        )
        struct_1h_ds = _latest_ds(
            db,
            select(StructureStateSnapshot.dataset_version)
            .where(StructureStateSnapshot.instrument_id == inst.id, StructureStateSnapshot.timeframe == cfg.htf_bias_timeframe, StructureStateSnapshot.structure_version == cfg.source_versions.market_structure)
            .order_by(StructureStateSnapshot.id.desc()).limit(1),
        )
        setup_15m_ds = _latest_ds(
            db,
            select(DetectedSetup.dataset_version)
            .where(DetectedSetup.instrument_id == inst.id, DetectedSetup.timeframe == cfg.setup_timeframe, DetectedSetup.setup_version == cfg.source_versions.intraday_setups)
            .order_by(DetectedSetup.id.desc()).limit(1),
        )
        cp_15m_ds = _latest_ds(
            db,
            select(DetectedChartPattern.dataset_version)
            .where(DetectedChartPattern.instrument_id == inst.id, DetectedChartPattern.timeframe == cfg.setup_timeframe, DetectedChartPattern.pattern_version == cfg.source_versions.chart_patterns)
            .order_by(DetectedChartPattern.id.desc()).limit(1),
        )
        cp_1h_ds = _latest_ds(
            db,
            select(DetectedChartPattern.dataset_version)
            .where(DetectedChartPattern.instrument_id == inst.id, DetectedChartPattern.timeframe == cfg.htf_bias_timeframe, DetectedChartPattern.pattern_version == cfg.source_versions.chart_patterns)
            .order_by(DetectedChartPattern.id.desc()).limit(1),
        )
        cand_5m_ds = _latest_ds(
            db,
            select(DetectedPattern.dataset_version)
            .where(DetectedPattern.instrument_id == inst.id, DetectedPattern.timeframe == cfg.primary_timeframe, DetectedPattern.pattern_version == cfg.source_versions.candlestick_patterns)
            .order_by(DetectedPattern.id.desc()).limit(1),
        )
        vol_5m_ds = _latest_ds(
            db,
            select(MarketContextSnapshot.dataset_version)
            .where(MarketContextSnapshot.underlying == underlying, MarketContextSnapshot.timeframe == cfg.primary_timeframe, MarketContextSnapshot.configuration_version == cfg.source_versions.volatility)
            .order_by(MarketContextSnapshot.id.desc()).limit(1),
        )
        opt_eod_ds = None
        if research_profile == "DERIVATIVES_ENRICHED_RESEARCH":
            opt_eod_ds = _latest_ds(
                db,
                select(OptionChainAnalysis.dataset_version)
                .where(OptionChainAnalysis.underlying == underlying, OptionChainAnalysis.configuration_version == cfg.source_versions.options_analysis)
                .order_by(OptionChainAnalysis.id.desc()).limit(1),
            )

        source_identities = {
            "features_1d": feat_1d_ds,
            "features_1h": feat_1h_counts,
            "features_5m": feat_5m_ds,
            "structure_1d": struct_1d_ds,
            "structure_1h": struct_1h_ds,
            "setups_15m": setup_15m_ds,
            "chart_patterns_15m": cp_15m_ds,
            "chart_patterns_1h": cp_1h_ds,
            "candlestick_5m": cand_5m_ds,
            "volatility_5m": vol_5m_ds,
            "options_eod": opt_eod_ds,
        }

        h = hashlib.sha256()
        h.update(f"{underlying}:{research_profile}:{cfg.version}:{cfg.config_hash}:{source_identities}".encode("utf-8"))
        for b in bars_5m:
            h.update(f"|{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close},{b.volume}".encode("utf-8"))
        dataset_version = f"pg_strat_{h.hexdigest()[:12]}"

        def _load_feat_lk(tf: str, ds: str | None):
            stmt = (
                select(
                    MarketFeature.available_at,
                    MarketFeature.timestamp,
                    MarketFeature.quality_status,
                    MarketFeature.source_dataset_version,
                    MarketFeature.features_json,
                )
                .where(
                    MarketFeature.instrument_id == inst.id,
                    MarketFeature.timeframe == tf,
                    MarketFeature.feature_version == cfg.source_versions.features,
                )
                .order_by(MarketFeature.available_at.asc())
            )
            if ds is not None:
                stmt = stmt.where(MarketFeature.source_dataset_version == ds)
            rows = list(db.execute(stmt).all())
            av = [r[0] for r in rows]
            vals = [
                {
                    "_available_at": r[0],
                    "_timestamp": r[1],
                    "_quality_status": r[2],
                    "_source_dataset_version": r[3],
                    **(r[4] or {}),
                }
                for r in rows
            ]

            def _fn(ts: datetime) -> dict[str, Any] | None:
                idx = bisect_right(av, ts) - 1
                return vals[idx] if idx >= 0 else None

            return _fn

        def _load_struct_lk(tf: str, ds: str | None):
            stmt = (
                select(StructureStateSnapshot.available_at, StructureStateSnapshot.structure_state)
                .where(
                    StructureStateSnapshot.instrument_id == inst.id,
                    StructureStateSnapshot.timeframe == tf,
                    StructureStateSnapshot.structure_version == cfg.source_versions.market_structure,
                )
                .order_by(StructureStateSnapshot.available_at.asc())
            )
            if ds is not None:
                stmt = stmt.where(StructureStateSnapshot.dataset_version == ds)
            rows = list(db.execute(stmt).all())
            av = [r[0] for r in rows]
            vals = [r[1] for r in rows]

            def _fn(ts: datetime) -> str:
                idx = bisect_right(av, ts) - 1
                return vals[idx] if idx >= 0 else "UNCERTAIN"

            return _fn

        # Load Phase 6.1 15M confirmed setups (strictly causal by greatest(available_at, confirmed_at) <= ts, VALID only)
        avail_col = func.greatest(DetectedSetup.available_at, DetectedSetup.confirmed_at)
        st_stmt = (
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
                DetectedSetup.setup_version == cfg.source_versions.intraday_setups,
                DetectedSetup.confirmed_at.is_not(None),
                DetectedSetup.data_quality == "VALID",
            )
            .order_by(avail_col.asc())
        )
        if setup_15m_ds is not None:
            st_stmt = st_stmt.where(DetectedSetup.dataset_version == setup_15m_ds)
        st_rows = list(db.execute(st_stmt).all())
        st_avail = [r[1] for r in st_rows]
        st_objs = [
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
            for r in st_rows
        ]

        def _setups_fn(ts: datetime) -> list[dict[str, Any]]:
            end_i = bisect_right(st_avail, ts)
            start_i = bisect_right(st_avail, ts - timedelta(hours=2))
            return [
                s
                for s in st_objs[start_i:end_i]
                if (s["expired_at"] is None or s["expired_at"] > ts)
                and (s["invalidated_at"] is None or s["invalidated_at"] > ts)
            ]

        # Load Phase 7.1 15M & 1H confirmed chart patterns separately by timeframe dataset
        cp_objs_all: list[dict[str, Any]] = []
        for tf, ds in ((cfg.setup_timeframe, cp_15m_ds), (cfg.htf_bias_timeframe, cp_1h_ds)):
            cp_stmt = (
                select(
                    DetectedChartPattern.pattern_uid,
                    DetectedChartPattern.confirmed_at,
                    DetectedChartPattern.pattern_type,
                    DetectedChartPattern.breakout_direction,
                    DetectedChartPattern.geometry_score,
                    DetectedChartPattern.invalidation_level,
                    DetectedChartPattern.expired_at,
                    DetectedChartPattern.invalidated_at,
                )
                .where(
                    DetectedChartPattern.instrument_id == inst.id,
                    DetectedChartPattern.timeframe == tf,
                    DetectedChartPattern.pattern_version == cfg.source_versions.chart_patterns,
                    DetectedChartPattern.confirmed_at.is_not(None),
                )
            )
            if ds is not None:
                cp_stmt = cp_stmt.where(DetectedChartPattern.dataset_version == ds)
            for r in db.execute(cp_stmt).all():
                cp_objs_all.append(
                    {
                        "pattern_uid": r[0],
                        "confirmed_at": r[1],
                        "pattern_type": r[2],
                        "breakout_direction": r[3],
                        "geometry_score": r[4],
                        "invalidation_level": r[5],
                        "expired_at": r[6],
                        "invalidated_at": r[7],
                        "timeframe": tf,
                        "status": "CONFIRMED",
                    }
                )
        cp_objs_all.sort(key=lambda p: p["confirmed_at"])
        cp_avail = [p["confirmed_at"] for p in cp_objs_all]

        def _chart_pats_fn(ts: datetime) -> list[dict[str, Any]]:
            end_i = bisect_right(cp_avail, ts)
            start_i = bisect_right(cp_avail, ts - timedelta(hours=4))
            return [
                p
                for p in cp_objs_all[start_i:end_i]
                if (p["expired_at"] is None or p["expired_at"] > ts)
                and (p["invalidated_at"] is None or p["invalidated_at"] > ts)
            ]

        # Load Phase 5 5M candlestick patterns
        pat_stmt = (
            select(DetectedPattern.confirmed_at, DetectedPattern.pattern_name, DetectedPattern.direction)
            .where(
                DetectedPattern.instrument_id == inst.id,
                DetectedPattern.timeframe == cfg.primary_timeframe,
                DetectedPattern.pattern_version == cfg.source_versions.candlestick_patterns,
                DetectedPattern.confirmed_at.is_not(None),
            )
            .order_by(DetectedPattern.confirmed_at.asc())
        )
        if cand_5m_ds is not None:
            pat_stmt = pat_stmt.where(DetectedPattern.dataset_version == cand_5m_ds)
        pat_rows = list(db.execute(pat_stmt).all())
        pat_avail = [r[0] for r in pat_rows]
        pat_objs = [{"pattern_name": r[1], "direction": r[2], "confirmation_status": "CONFIRMED"} for r in pat_rows]

        def _cand_5m_fn(ts: datetime) -> list[dict[str, Any]]:
            end_i = bisect_right(pat_avail, ts)
            start_i = bisect_right(pat_avail, ts - timedelta(minutes=15))
            return pat_objs[start_i:end_i]

        # Load Phase 9.1 MarketContextSnapshots
        mcs_stmt = (
            select(
                MarketContextSnapshot.as_of,
                MarketContextSnapshot.volatility_regime,
                MarketContextSnapshot.event_risk,
                MarketContextSnapshot.data_quality,
            )
            .where(
                MarketContextSnapshot.underlying == underlying,
                MarketContextSnapshot.timeframe == cfg.primary_timeframe,
                MarketContextSnapshot.configuration_version == cfg.source_versions.volatility,
            )
            .order_by(MarketContextSnapshot.as_of.asc())
        )
        if vol_5m_ds is not None:
            mcs_stmt = mcs_stmt.where(MarketContextSnapshot.dataset_version == vol_5m_ds)
        mcs_rows = list(db.execute(mcs_stmt).all())
        mcs_avail = [r[0] for r in mcs_rows]
        mcs_objs = [
            {"as_of": r[0], "volatility_regime": r[1], "event_risk": r[2], "data_quality": r[3]}
            for r in mcs_rows
        ]

        def _mcs_fn(ts: datetime) -> dict[str, Any] | None:
            idx = bisect_right(mcs_avail, ts) - 1
            return mcs_objs[idx] if idx >= 0 else None

        deriv_fn = None
        if research_profile == "DERIVATIVES_ENRICHED_RESEARCH":
            oca_stmt = (
                select(
                    OptionChainAnalysis.id,
                    OptionChainAnalysis.available_at,
                    OptionChainAnalysis.trading_date,
                    OptionChainAnalysis.expiry,
                    OptionChainAnalysis.pcr_oi,
                    OptionChainAnalysis.max_pain_strike,
                    OptionChainAnalysis.atm_iv,
                )
                .where(
                    OptionChainAnalysis.underlying == underlying,
                    OptionChainAnalysis.configuration_version == cfg.source_versions.options_analysis,
                )
                .order_by(OptionChainAnalysis.available_at.asc(), OptionChainAnalysis.expiry.asc())
            )
            if opt_eod_ds is not None:
                oca_stmt = oca_stmt.where(OptionChainAnalysis.dataset_version == opt_eod_ds)
            oca_rows = list(db.execute(oca_stmt).all())
            oca_avail = [r[1] for r in oca_rows]
            oca_objs = [
                {
                    "snapshot_id": r[0],
                    "available_at": r[1],
                    "trading_date": r[2],
                    "expiry": r[3],
                    "pcr_oi": r[4],
                    "max_pain_strike": r[5],
                    "atm_iv": r[6],
                    "data_quality": "LAGGED_EOD",
                }
                for r in oca_rows
            ]

            def _deriv_lk(ts: datetime) -> dict[str, Any] | None:
                end_i = bisect_right(oca_avail, ts)
                if end_i <= 0:
                    return None
                latest_avail = oca_avail[end_i - 1]
                ts_date = ts.astimezone(IST).date()
                # Collect all expiries at the latest available_at, pick nearest unexpired expiry
                j = end_i - 1
                candidates_at_avail = []
                while j >= 0 and oca_avail[j] == latest_avail:
                    if oca_objs[j]["expiry"] >= ts_date:
                        candidates_at_avail.append(oca_objs[j])
                    j -= 1
                if candidates_at_avail:
                    return min(candidates_at_avail, key=lambda c: (c["expiry"], c["snapshot_id"]))
                return oca_objs[end_i - 1]

            deriv_fn = _deriv_lk

        ledger: list[DecisionLedgerRecord] = []
        signals, events = scan_strategy_signals(
            bars_5m=bars_5m,
            config=cfg,
            daily_features_fn=_load_feat_lk(cfg.daily_trend_timeframe, feat_1d_ds),
            htf_features_fn=_load_feat_lk(cfg.htf_bias_timeframe, None),
            features_5m_fn=_load_feat_lk(cfg.primary_timeframe, feat_5m_ds),
            daily_structure_fn=_load_struct_lk(cfg.daily_trend_timeframe, struct_1d_ds),
            htf_structure_fn=_load_struct_lk(cfg.htf_bias_timeframe, struct_1h_ds),
            setups_fn=_setups_fn,
            chart_patterns_fn=_chart_pats_fn,
            candlestick_5m_fn=_cand_5m_fn,
            market_context_fn=_mcs_fn,
            derivatives_context_fn=deriv_fn,
            research_profile=research_profile,
            source_dataset_identities=source_identities,
            dataset_version=dataset_version,
            cancel_check=_is_cancelled,
            ledger_out=ledger,
        )

        # Persist StrategySignals in batches
        uid_to_id: dict[str, int] = {}
        for i in range(0, len(signals), batch_size):
            if _is_cancelled():
                raise StrategyReplayCancelled("Cancelled during StrategySignal insert.")
            batch = signals[i : i + batch_size]
            vals = [
                {
                    "signal_uid": s.signal_uid,
                    "strategy_name": s.strategy_name,
                    "underlying": s.underlying,
                    "timeframe": s.timeframe,
                    "decision": s.decision,
                    "lifecycle_status": s.lifecycle_status,
                    "signal_timestamp": s.signal_timestamp,
                    "available_at": s.available_at,
                    "expired_at": s.expired_at,
                    "invalidated_at": s.invalidated_at,
                    "daily_trend": s.daily_trend,
                    "htf_bias": s.htf_bias,
                    "volatility_regime": s.volatility_regime,
                    "research_profile": s.research_profile,
                    "source_episode_key": s.source_episode_key,
                    "invalidation_level": s.invalidation_level,
                    "source_dataset_identities_json": s.source_dataset_identities,
                    "supporting_evidence_json": s.supporting_evidence,
                    "conflicting_evidence_json": s.conflicting_evidence,
                    "rejection_reasons_json": s.rejection_reasons,
                    "metadata_json": s.metadata_json,
                    "strategy_version": s.strategy_version,
                    "configuration_hash": s.configuration_hash,
                    "dataset_version": s.dataset_version,
                    "confidence_probability": None,
                    "execution_authorized": False,
                }
                for s in batch
            ]
            stmt = (
                pg_insert(StrategySignal)
                .values(vals)
                .on_conflict_do_nothing(constraint="uq_strat_sig_uid_ver_ds")
                .returning(StrategySignal.signal_uid, StrategySignal.id)
            )
            for uid, sid in db.execute(stmt).all():
                uid_to_id[uid] = sid
            db.flush()

        # Persist lifecycle events
        ev_vals = [
            {
                "signal_id": uid_to_id[e["signal_uid"]],
                "event_type": e["event_type"],
                "event_timestamp": e["event_timestamp"],
                "previous_status": e["previous_status"],
                "new_status": e["new_status"],
                "reason": e["reason"],
            }
            for e in events
            if e["signal_uid"] in uid_to_id
        ]
        for i in range(0, len(ev_vals), batch_size):
            db.execute(
                pg_insert(StrategySignalLifecycleEvent)
                .values(ev_vals[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_strat_ev_id")
            )

        # Persist complete DecisionLedger in batches of 2000 (keeps bind params < 65535)
        ledger_batch_sz = 2000
        for i in range(0, len(ledger), ledger_batch_sz):
            if _is_cancelled():
                raise StrategyReplayCancelled("Cancelled during StrategyDecisionLedger insert.")
            l_vals = [
                {
                    "underlying": underlying,
                    "timeframe": cfg.primary_timeframe,
                    "research_profile": r.research_profile,
                    "strategy_version": cfg.version,
                    "dataset_version": dataset_version,
                    "decision_timestamp": r.decision_timestamp,
                    "available_at": r.available_at,
                    "decision": r.decision,
                    "strategy_name": r.strategy_name,
                    "source_episode_key": r.source_episode_key,
                    "rejection_reasons_json": r.rejection_reasons,
                    "daily_trend": r.daily_trend,
                    "htf_bias": r.htf_bias,
                    "volatility_regime": r.volatility_regime,
                    "confidence_probability": None,
                    "execution_authorized": False,
                }
                for r in ledger[i : i + ledger_batch_sz]
            ]
            db.execute(
                pg_insert(StrategyDecisionLedger)
                .values(l_vals)
                .on_conflict_do_nothing(constraint="uq_strat_ledger_ts")
            )
            db.flush()

        audit = audit_strategy_quality(
            signals,
            ledger,
            processed_bars=len(bars_5m),
            strict_intraday_expiry_ist=cfg.session_policy.strict_intraday_expiry_ist,
            source_dataset_identities=source_identities,
        )
        if audit["quality_audit_status"] != "PASSED":
            raise RuntimeError(f"Strategy quality audit FAILED: {audit}")
        if _is_cancelled():
            raise StrategyReplayCancelled("Cancelled before final commit.")

        db.add(
            StrategyQualityReport(
                job_id=job.id,
                total_signals=audit["total_signals"],
                duplicate_signals=audit["duplicate_signals"],
                timestamp_violations=audit["timestamp_violations"],
                missing_evidence_count=audit["missing_evidence_count"],
                quality_audit_status=audit["quality_audit_status"],
                report_json=audit,
            )
        )

        dur = time.perf_counter() - t0
        peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
        job.job_status = "COMPLETED"
        job.processed_bars = len(bars_5m)
        job.signals_generated = len(signals)
        job.buy_ce_count = audit["buy_ce_count"]
        job.buy_pe_count = audit["buy_pe_count"]
        job.no_trade_count = audit["no_trade_count"]
        job.computation_duration = round(dur, 4)
        job.peak_memory_mb = round(peak_mb, 2)
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        db.rollback()
        job.job_status = "CANCELLED" if isinstance(exc, StrategyReplayCancelled) or "cancelled" in str(exc).lower() else "FAILED"
        job.error_details = str(exc)
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise
