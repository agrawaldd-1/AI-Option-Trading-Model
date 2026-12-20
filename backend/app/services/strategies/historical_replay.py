import hashlib
import resource
import time
import uuid
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.chart_patterns import DetectedChartPattern
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot
from app.models.patterns import DetectedPattern
from app.models.phase9_intelligence import MarketContextSnapshot
from app.models.setups import DetectedSetup
from app.models.strategies import (
    StrategyComputationJob,
    StrategyDefinitionModel,
    StrategyQualityReport,
    StrategySignal,
    StrategySignalLifecycleEvent,
)
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.strategies.configuration import StrategiesConfig, load_strategies_config
from app.services.strategies.engine import scan_strategy_signals
from app.services.strategies.quality import audit_strategy_quality
from app.services.strategies.registry import STRATEGY_REGISTRY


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


def run_strategy_historical_replay(
    db: Session,
    underlying: str = "NIFTY",
    config: StrategiesConfig | None = None,
    batch_size: int = 1000,
) -> StrategyComputationJob:
    """
    Run strictly causal Phase 10 Rule-Based Strategy Replay over NIFTY 5M bars,
    consuming pinned upstream Phase 4–9.1 outputs with dataset_version isolation.
    """
    cfg = config or load_strategies_config()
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
            f"Strategy replay already RUNNING for underlying={underlying}, version={cfg.version}."
        ) from exc

    t0 = time.perf_counter()

    def _is_cancelled() -> bool:
        st = db.execute(
            select(StrategyComputationJob.job_status).where(StrategyComputationJob.id == job.id)
        ).scalar_one_or_none()
        return st == "CANCELLED"

    try:
        bars_5m = _load_5m_bars(db, inst.id)

        # Isolate upstream dataset versions
        vol_ds = db.execute(
            select(MarketContextSnapshot.dataset_version)
            .where(
                MarketContextSnapshot.underlying == underlying,
                MarketContextSnapshot.timeframe == cfg.primary_timeframe,
                MarketContextSnapshot.configuration_version == cfg.source_versions.volatility,
            )
            .order_by(MarketContextSnapshot.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        cp_ds = db.execute(
            select(DetectedChartPattern.dataset_version)
            .where(
                DetectedChartPattern.instrument_id == inst.id,
                DetectedChartPattern.timeframe.in_([cfg.setup_timeframe, cfg.htf_bias_timeframe]),
                DetectedChartPattern.pattern_version == cfg.source_versions.chart_patterns,
            )
            .order_by(DetectedChartPattern.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        setup_ds = db.execute(
            select(DetectedSetup.dataset_version)
            .where(
                DetectedSetup.instrument_id == inst.id,
                DetectedSetup.timeframe == cfg.setup_timeframe,
                DetectedSetup.setup_version == cfg.source_versions.intraday_setups,
            )
            .order_by(DetectedSetup.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        h = hashlib.sha256()
        h.update(f"{underlying}:{cfg.version}:{cfg.config_hash}:{vol_ds}:{cp_ds}:{setup_ds}".encode("utf-8"))
        for b in bars_5m:
            h.update(f"|{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close}".encode("utf-8"))
        dataset_version = f"pg_strat_{h.hexdigest()[:12]}"

        def _load_feat_lk(tf: str):
            rows = list(
                db.execute(
                    select(MarketFeature.available_at, MarketFeature.features_json)
                    .where(
                        MarketFeature.instrument_id == inst.id,
                        MarketFeature.timeframe == tf,
                        MarketFeature.feature_version == cfg.source_versions.features,
                    )
                    .order_by(MarketFeature.available_at.asc())
                ).all()
            )
            av = [r[0] for r in rows]
            vals = [r[1] for r in rows]

            def _fn(ts: datetime) -> dict[str, Any] | None:
                idx = bisect_right(av, ts) - 1
                return vals[idx] if idx >= 0 else None

            return _fn

        def _load_struct_lk(tf: str):
            rows = list(
                db.execute(
                    select(StructureStateSnapshot.available_at, StructureStateSnapshot.structure_state)
                    .where(
                        StructureStateSnapshot.instrument_id == inst.id,
                        StructureStateSnapshot.timeframe == tf,
                        StructureStateSnapshot.structure_version == cfg.source_versions.market_structure,
                    )
                    .order_by(StructureStateSnapshot.available_at.asc())
                ).all()
            )
            av = [r[0] for r in rows]
            vals = [r[1] for r in rows]

            def _fn(ts: datetime) -> str:
                idx = bisect_right(av, ts) - 1
                return vals[idx] if idx >= 0 else "UNCERTAIN"

            return _fn

        # Load Phase 6.1 15M confirmed setups (sorted by confirmed_at for strictly causal lookup)
        st_stmt = (
            select(
                DetectedSetup.confirmed_at,
                DetectedSetup.setup_name,
                DetectedSetup.direction,
                DetectedSetup.data_quality,
                DetectedSetup.expired_at,
                DetectedSetup.invalidated_at,
            )
            .where(
                DetectedSetup.instrument_id == inst.id,
                DetectedSetup.timeframe == cfg.setup_timeframe,
                DetectedSetup.setup_version == cfg.source_versions.intraday_setups,
                DetectedSetup.confirmed_at.is_not(None),
            )
            .order_by(DetectedSetup.confirmed_at.asc())
        )
        if setup_ds is not None:
            st_stmt = st_stmt.where(DetectedSetup.dataset_version == setup_ds)
        st_rows = list(db.execute(st_stmt).all())
        st_avail = [r[0] for r in st_rows]
        st_objs = [
            {
                "confirmed_at": r[0],
                "setup_type": r[1],
                "direction": r[2],
                "quality_score": 0.75 if r[3] == "VALID" else 0.5,
                "expired_at": r[4],
                "invalidated_at": r[5],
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

        # Load Phase 7.1 15M/1H confirmed chart patterns
        cp_stmt = (
            select(
                DetectedChartPattern.confirmed_at,
                DetectedChartPattern.pattern_type,
                DetectedChartPattern.breakout_direction,
                DetectedChartPattern.geometry_score,
                DetectedChartPattern.expired_at,
                DetectedChartPattern.invalidated_at,
            )
            .where(
                DetectedChartPattern.instrument_id == inst.id,
                DetectedChartPattern.timeframe.in_([cfg.setup_timeframe, cfg.htf_bias_timeframe]),
                DetectedChartPattern.pattern_version == cfg.source_versions.chart_patterns,
                DetectedChartPattern.confirmed_at.is_not(None),
            )
            .order_by(DetectedChartPattern.confirmed_at.asc())
        )
        if cp_ds is not None:
            cp_stmt = cp_stmt.where(DetectedChartPattern.dataset_version == cp_ds)
        cp_rows = list(db.execute(cp_stmt).all())
        cp_avail = [r[0] for r in cp_rows]
        cp_objs = [
            {
                "confirmed_at": r[0],
                "pattern_type": r[1],
                "breakout_direction": r[2],
                "geometry_score": r[3],
                "expired_at": r[4],
                "invalidated_at": r[5],
                "status": "CONFIRMED",
            }
            for r in cp_rows
        ]

        def _chart_pats_fn(ts: datetime) -> list[dict[str, Any]]:
            end_i = bisect_right(cp_avail, ts)
            start_i = bisect_right(cp_avail, ts - timedelta(hours=4))
            return [
                p
                for p in cp_objs[start_i:end_i]
                if (p["expired_at"] is None or p["expired_at"] > ts)
                and (p["invalidated_at"] is None or p["invalidated_at"] > ts)
            ]

        # Load Phase 5 5M candlestick patterns
        pat_rows = list(
            db.execute(
                select(DetectedPattern.confirmed_at, DetectedPattern.pattern_name, DetectedPattern.direction)
                .where(
                    DetectedPattern.instrument_id == inst.id,
                    DetectedPattern.timeframe == cfg.primary_timeframe,
                    DetectedPattern.pattern_version == cfg.source_versions.candlestick_patterns,
                    DetectedPattern.confirmed_at.is_not(None),
                )
                .order_by(DetectedPattern.confirmed_at.asc())
            ).all()
        )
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
        if vol_ds is not None:
            mcs_stmt = mcs_stmt.where(MarketContextSnapshot.dataset_version == vol_ds)
        mcs_rows = list(db.execute(mcs_stmt).all())
        mcs_avail = [r[0] for r in mcs_rows]
        mcs_objs = [{"volatility_regime": r[1], "event_risk": r[2], "data_quality": r[3]} for r in mcs_rows]

        def _mcs_fn(ts: datetime) -> dict[str, Any] | None:
            idx = bisect_right(mcs_avail, ts) - 1
            return mcs_objs[idx] if idx >= 0 else None

        try:
            signals, events = scan_strategy_signals(
                bars_5m=bars_5m,
                config=cfg,
                daily_features_fn=_load_feat_lk(cfg.daily_trend_timeframe),
                htf_features_fn=_load_feat_lk(cfg.htf_bias_timeframe),
                features_5m_fn=_load_feat_lk(cfg.primary_timeframe),
                daily_structure_fn=_load_struct_lk(cfg.daily_trend_timeframe),
                htf_structure_fn=_load_struct_lk(cfg.htf_bias_timeframe),
                setups_fn=_setups_fn,
                chart_patterns_fn=_chart_pats_fn,
                candlestick_5m_fn=_cand_5m_fn,
                market_context_fn=_mcs_fn,
                dataset_version=dataset_version,
                cancel_check=_is_cancelled,
            )
        except RuntimeError as exc:
            if "cancelled" in str(exc).lower():
                raise StrategyReplayCancelled(str(exc)) from exc
            raise

        qual = audit_strategy_quality(signals)
        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        peak_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        now_utc = datetime.now(timezone.utc)

        if qual["quality_audit_status"] != "PASSED":
            db.rollback()
            db.add(StrategyQualityReport(job_id=job.id, **qual))
            persisted = db.get(StrategyComputationJob, job.id)
            if persisted:
                persisted.job_status = "FAILED"
                persisted.error_details = f"Strategy quality audit failed: {qual}"
                persisted.computation_duration = elapsed
                persisted.peak_memory_mb = peak_mb
                persisted.completed_at = now_utc
            db.commit()
            db.refresh(job)
            return job

        sig_rows = [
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
            for s in signals
        ]
        for i in range(0, len(sig_rows), batch_size):
            db.execute(
                pg_insert(StrategySignal)
                .values(sig_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_strat_sig_uid_ver_ds")
            )
        db.flush()

        uid_to_id = dict(
            db.execute(
                select(StrategySignal.signal_uid, StrategySignal.id).where(
                    StrategySignal.strategy_version == cfg.version,
                    StrategySignal.dataset_version == dataset_version,
                )
            ).all()
        )
        ev_rows = [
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
        for i in range(0, len(ev_rows), batch_size):
            db.execute(
                pg_insert(StrategySignalLifecycleEvent)
                .values(ev_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_strat_ev_id")
            )

        if _is_cancelled():
            raise StrategyReplayCancelled("Cancelled before final commit.")

        db.add(StrategyQualityReport(job_id=job.id, **qual))
        job.processed_bars = len(bars_5m)
        job.signals_generated = len(signals)
        job.buy_ce_count = sum(1 for s in signals if s.decision == "BUY_CE")
        job.buy_pe_count = sum(1 for s in signals if s.decision == "BUY_PE")
        job.no_trade_count = sum(1 for s in signals if s.decision == "NO_TRADE")
        job.computation_duration = elapsed
        job.peak_memory_mb = peak_mb
        job.job_status = "COMPLETED"
        job.completed_at = now_utc
        db.commit()
        db.refresh(job)
        return job
    except StrategyReplayCancelled:
        db.rollback()
        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        persisted = db.get(StrategyComputationJob, job.id)
        if persisted:
            persisted.job_status = "CANCELLED"
            persisted.computation_duration = elapsed
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(persisted)
            return persisted
        return job
    except Exception as exc:
        db.rollback()
        persisted = db.get(StrategyComputationJob, job.id)
        if persisted:
            persisted.job_status = "FAILED"
            persisted.error_details = str(exc)
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
