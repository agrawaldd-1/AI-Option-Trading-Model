import hashlib
import resource
import time
import uuid
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.chart_patterns import ChartPatternDetectionJob, ChartPatternQualityReport
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot, SwingPoint
from app.models.patterns import DetectedPattern
from app.repositories.chart_patterns import ChartPatternRepository
from app.services.chart_patterns.configuration import ChartPatternsConfig, load_chart_patterns_config
from app.services.chart_patterns.engine import ChartPatternReplayCancelled, scan_chart_patterns
from app.services.chart_patterns.quality import audit_chart_pattern_quality
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar


class ConcurrentChartPatternJobError(Exception):
    """Raised when an identical Phase 7 replay job is already RUNNING."""


class _FeatureLookup:
    def __init__(self, rows: list[tuple[datetime, dict[str, Any]]]) -> None:
        self._avail = [r[0] for r in rows]
        self._vals = [r[1] for r in rows]

    def get_as_of(self, ts: datetime, max_stale_seconds: int | None = None) -> dict[str, Any] | None:
        idx = bisect_right(self._avail, ts) - 1
        if idx < 0:
            return None
        if max_stale_seconds is not None and (ts - self._avail[idx]).total_seconds() > max_stale_seconds:
            return None
        return self._vals[idx]


def _candle_close_time(ts: datetime, tf: str, source_version: str) -> datetime:
    if tf == "5m":
        return ts + timedelta(minutes=5)
    if tf == "15m":
        return ts + timedelta(minutes=15)
    if tf == "1h":
        return ts + timedelta(minutes=15 if source_version == "agg_5m_to_1h_session_end" else 60)
    return ts


def run_chart_pattern_historical_replay(
    db: Session,
    instrument_id: int,
    timeframe: str,
    config: ChartPatternsConfig | None = None,
) -> ChartPatternDetectionJob:
    """Run causal Phase 7 chart pattern replay consuming Phase 4 v1.0.1, Phase 5 v1.0.0, and Phase 6 v1.0.1 swings."""
    cfg = config or load_chart_patterns_config()
    inst = db.get(Instrument, instrument_id)
    if inst is None:
        raise ValueError(f"Instrument {instrument_id} not found.")

    repo = ChartPatternRepository(db)
    def_id_map = repo.sync_definitions(cfg)

    job = ChartPatternDetectionJob(
        batch_id=str(uuid.uuid4()),
        instrument_id=instrument_id,
        timeframe=timeframe,
        configuration_version=cfg.version,
        job_status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    try:
        db.commit()
        db.refresh(job)
    except IntegrityError as exc:
        db.rollback()
        raise ConcurrentChartPatternJobError(
            f"Chart pattern replay already RUNNING for instrument={instrument_id}, timeframe={timeframe}."
        ) from exc

    t0 = time.perf_counter()
    try:
        candle_rows = list(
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
                    MarketCandle.timeframe == timeframe,
                    MarketCandle.quality_status == "VALID",
                )
                .order_by(MarketCandle.timestamp.asc())
            ).all()
        )
        bars = [
            b
            for r in candle_rows
            if is_valid_candle_bar(
                b := CandleBar(
                    timestamp=r[0],
                    candle_close_time=_candle_close_time(r[0], timeframe, r[7]),
                    open=float(r[1]),
                    high=float(r[2]),
                    low=float(r[3]),
                    close=float(r[4]),
                    volume=int(r[5]),
                    quality_status=r[6],
                    source_version=r[7],
                ),
                timeframe,
            )
        ]

        # Isolate upstream Phase 6 swings to a single compatible dataset snapshot
        sw_ds = db.execute(
            select(SwingPoint.dataset_version)
            .where(
                SwingPoint.instrument_id == instrument_id,
                SwingPoint.timeframe == timeframe,
                SwingPoint.structure_version == cfg.source_versions.market_structure,
            )
            .order_by(SwingPoint.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        feat_cnt = db.execute(
            select(MarketFeature.id)
            .where(
                MarketFeature.instrument_id == instrument_id,
                MarketFeature.timeframe == timeframe,
                MarketFeature.feature_version == cfg.source_versions.features,
            )
            .order_by(MarketFeature.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        pat_cnt = db.execute(
            select(DetectedPattern.id)
            .where(
                DetectedPattern.instrument_id == instrument_id,
                DetectedPattern.timeframe == timeframe,
                DetectedPattern.pattern_version == cfg.source_versions.candlestick_patterns,
            )
            .order_by(DetectedPattern.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        if bars:
            h = hashlib.sha256()
            h.update(
                f"{inst.symbol}:{timeframe}:{cfg.source_versions.features}:{feat_cnt}:{cfg.source_versions.market_structure}:{sw_ds}:{cfg.source_versions.candlestick_patterns}:{pat_cnt}".encode("utf-8")
            )
            for b in bars:
                h.update(f"|{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close},{b.volume}".encode("utf-8"))
            dataset_version = f"pg_{h.hexdigest()[:12]}"
        else:
            dataset_version = "pg_empty"

        bar_idx_by_ts = {b.timestamp: idx for idx, b in enumerate(bars)}

        # Load Phase 6 confirmed swings from the isolated compatible snapshot
        sw_stmt = (
            select(
                SwingPoint.id,
                SwingPoint.swing_type,
                SwingPoint.price,
                SwingPoint.pivot_timestamp,
                SwingPoint.confirmation_timestamp,
                SwingPoint.available_at,
                SwingPoint.prominence_atr,
                SwingPoint.structure_label,
                SwingPoint.is_protected,
            )
            .where(
                SwingPoint.instrument_id == instrument_id,
                SwingPoint.timeframe == timeframe,
                SwingPoint.structure_version == cfg.source_versions.market_structure,
            )
            .order_by(SwingPoint.pivot_timestamp.asc())
        )
        if sw_ds is not None:
            sw_stmt = sw_stmt.where(SwingPoint.dataset_version == sw_ds)
        sw_rows = list(db.execute(sw_stmt).all())
        swings = [
            SwingPointRecord(
                uid=f"SW:{r[0]}",
                swing_type=r[1],
                price=float(r[2]),
                pivot_timestamp=r[3],
                pivot_bar_index=bar_idx_by_ts[r[3]],
                confirmation_timestamp=r[4],
                available_at=r[5],
                prominence_atr=r[6],
                structure_label=r[7],
                is_protected=r[8],
            )
            for r in sw_rows
            if r[3] in bar_idx_by_ts
        ]

        def _load_feat(iid: int, tf: str) -> _FeatureLookup:
            rows = list(
                db.execute(
                    select(MarketFeature.available_at, MarketFeature.features_json)
                    .where(
                        MarketFeature.instrument_id == iid,
                        MarketFeature.timeframe == tf,
                        MarketFeature.feature_version == cfg.source_versions.features,
                    )
                    .order_by(MarketFeature.available_at.asc())
                ).all()
            )
            return _FeatureLookup([(r[0], r[1]) for r in rows])

        base_lk = _load_feat(instrument_id, timeframe)
        htf_tf = "1d" if timeframe == "1h" else "1h"
        htf_lk = _load_feat(instrument_id, htf_tf)
        base_stale = cfg.max_context_staleness_seconds.get(timeframe, 1800)
        htf_stale = cfg.max_context_staleness_seconds.get(htf_tf, 7200)

        def _feat_fn(ts: datetime) -> dict[str, Any] | None:
            return base_lk.get_as_of(ts, max_stale_seconds=base_stale)

        def _htf_fn(ts: datetime) -> dict[str, Any] | None:
            return htf_lk.get_as_of(ts, max_stale_seconds=htf_stale)

        # Lightweight structure snapshot lookup
        snap_rows = list(
            db.execute(
                select(StructureStateSnapshot.available_at, StructureStateSnapshot.structure_state)
                .where(
                    StructureStateSnapshot.instrument_id == instrument_id,
                    StructureStateSnapshot.timeframe == timeframe,
                    StructureStateSnapshot.structure_version == cfg.source_versions.market_structure,
                )
                .order_by(StructureStateSnapshot.available_at.asc())
            ).all()
        )
        snap_avail = [r[0] for r in snap_rows]
        snap_vals = [r[1] for r in snap_rows]

        def _struct_fn(ts: datetime) -> str:
            idx = bisect_right(snap_avail, ts) - 1
            return snap_vals[idx] if idx >= 0 else "UNCERTAIN"

        # Lightweight Phase 5 pattern lookup
        pat_rows = list(
            db.execute(
                select(DetectedPattern.available_at, DetectedPattern.pattern_name, DetectedPattern.confirmed_at)
                .where(
                    DetectedPattern.instrument_id == instrument_id,
                    DetectedPattern.timeframe == timeframe,
                    DetectedPattern.pattern_version == cfg.source_versions.candlestick_patterns,
                )
                .order_by(DetectedPattern.available_at.asc())
            ).all()
        )
        pat_avail = [r[0] for r in pat_rows]

        class _PInfo:
            __slots__ = ("pattern_name", "confirmed_at")

            def __init__(self, n: str, c: datetime | None) -> None:
                self.pattern_name = n
                self.confirmed_at = c

        pat_objs = [_PInfo(r[1], r[2]) for r in pat_rows]

        def _pat_fn(ts: datetime) -> list[Any]:
            end_i = bisect_right(pat_avail, ts)
            start_i = max(0, end_i - 5)
            return [p for p in pat_objs[start_i:end_i] if p.confirmed_at is not None and p.confirmed_at <= ts]

        def _is_cancelled() -> bool:
            status = db.execute(
                select(ChartPatternDetectionJob.job_status).where(ChartPatternDetectionJob.id == job.id)
            ).scalar_one_or_none()
            return status == "CANCELLED"

        try:
            patterns, events = scan_chart_patterns(
                bars=bars,
                swings=swings,
                instrument=inst.symbol,
                timeframe=timeframe,
                config=cfg,
                feature_lookup=_feat_fn,
                htf_lookup=_htf_fn,
                structure_state_lookup=_struct_fn,
                patterns_lookup=_pat_fn,
                dataset_version=dataset_version,
                cancel_check=_is_cancelled,
            )
        except ChartPatternReplayCancelled:
            db.rollback()
            elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
            persisted = db.get(ChartPatternDetectionJob, job.id)
            if persisted:
                persisted.job_status = "CANCELLED"
                persisted.computation_duration = elapsed
                persisted.completed_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(persisted)
                return persisted
            return job

        if _is_cancelled():
            db.rollback()
            elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
            persisted = db.get(ChartPatternDetectionJob, job.id)
            if persisted:
                persisted.job_status = "CANCELLED"
                persisted.computation_duration = elapsed
                persisted.completed_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(persisted)
                return persisted
            return job

        qual = audit_chart_pattern_quality(
            bars=bars,
            swings=swings,
            instrument=inst.symbol,
            timeframe=timeframe,
            config=cfg,
            full_patterns=patterns,
            full_events=events,
            feature_lookup=_feat_fn,
            htf_lookup=_htf_fn,
            structure_state_lookup=_struct_fn,
            patterns_lookup=_pat_fn,
        )
        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        peak_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        now_utc = datetime.now(timezone.utc)

        if qual["quality_audit_status"] != "PASSED":
            db.rollback()
            db.add(ChartPatternQualityReport(job_id=job.id, **qual))
            persisted = db.get(ChartPatternDetectionJob, job.id)
            if persisted:
                persisted.job_status = "FAILED"
                persisted.error_details = f"Chart pattern quality audit failed: {qual}"
                persisted.computation_duration = elapsed
                persisted.peak_memory_mb = peak_mb
                persisted.completed_at = now_utc
            db.commit()
            db.refresh(job)
            return job

        written = repo.persist_patterns(instrument_id, timeframe, patterns, events, def_id_map, dataset_version)

        if _is_cancelled():
            db.rollback()
            persisted = db.get(ChartPatternDetectionJob, job.id)
            if persisted:
                persisted.job_status = "CANCELLED"
                persisted.computation_duration = elapsed
                persisted.peak_memory_mb = peak_mb
                persisted.completed_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(persisted)
                return persisted
            return job

        db.add(ChartPatternQualityReport(job_id=job.id, **qual))
        job.processed_candles = len(bars)
        job.detected_patterns_count = written
        job.computation_duration = elapsed
        job.peak_memory_mb = peak_mb
        job.job_status = "COMPLETED"
        job.completed_at = now_utc
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        db.rollback()
        persisted = db.get(ChartPatternDetectionJob, job.id)
        if persisted:
            persisted.job_status = "FAILED"
            persisted.error_details = str(exc)
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
