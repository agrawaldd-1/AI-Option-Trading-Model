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

from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureDetectionJob, StructureQualityReport
from app.models.patterns import DetectedPattern
from app.models.setups import SetupDetectionJob
from app.repositories.phase6 import Phase6Repository
from app.services.intraday_setups.configuration import IntradaySetupsConfig, load_intraday_setups_config
from app.services.intraday_setups.engine import scan_intraday_setups
from app.services.intraday_setups.quality import audit_structure_and_setups_quality
from app.services.market_structure.configuration import MarketStructureConfig, load_market_structure_config
from app.services.market_structure.engine import run_market_structure_engine
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar


class ConcurrentPhase6JobError(Exception):
    """Raised when an identical Phase 6 replay job is already RUNNING."""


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


def run_phase6_historical_replay(
    db: Session,
    instrument_id: int,
    timeframe: str,
    ms_config: MarketStructureConfig | None = None,
    setup_config: IntradaySetupsConfig | None = None,
) -> tuple[StructureDetectionJob, SetupDetectionJob]:
    """Run causal Phase 6 Market Structure + Intraday Setup historical replay with lightweight memory footprint."""
    ms_cfg = ms_config or load_market_structure_config()
    st_cfg = setup_config or load_intraday_setups_config()

    inst = db.get(Instrument, instrument_id)
    if inst is None:
        raise ValueError(f"Instrument {instrument_id} not found.")

    repo = Phase6Repository(db)
    def_id_map = repo.sync_setup_definitions(st_cfg)

    ms_job = StructureDetectionJob(
        batch_id=str(uuid.uuid4()),
        instrument_id=instrument_id,
        timeframe=timeframe,
        configuration_version=ms_cfg.version,
        job_status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    st_job = SetupDetectionJob(
        batch_id=str(uuid.uuid4()),
        instrument_id=instrument_id,
        timeframe=timeframe,
        configuration_version=st_cfg.version,
        job_status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add_all([ms_job, st_job])
    try:
        db.commit()
        db.refresh(ms_job)
        db.refresh(st_job)
    except IntegrityError as exc:
        db.rollback()
        raise ConcurrentPhase6JobError(
            f"Phase 6 replay already RUNNING for instrument={instrument_id}, timeframe={timeframe}."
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
            for row in candle_rows
            if is_valid_candle_bar(
                b := CandleBar(
                    timestamp=row[0],
                    candle_close_time=_candle_close_time(row[0], timeframe, row[7]),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=int(row[5]),
                    quality_status=row[6],
                    source_version=row[7],
                ),
                timeframe,
            )
        ]

        if bars:
            h = hashlib.sha256()
            h.update(
                f"{inst.symbol}:{timeframe}:{ms_cfg.source_versions.features}:{ms_cfg.source_versions.candlestick_patterns}".encode("utf-8")
            )
            for b in bars:
                h.update(
                    f"|{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close},{b.volume},{b.source_version}".encode("utf-8")
                )
            dataset_version = f"pg_{h.hexdigest()[:12]}"
        else:
            dataset_version = "pg_empty"

        def _load_lookup(iid: int, tf: str) -> _FeatureLookup:
            rows = list(
                db.execute(
                    select(MarketFeature.available_at, MarketFeature.features_json)
                    .where(
                        MarketFeature.instrument_id == iid,
                        MarketFeature.timeframe == tf,
                        MarketFeature.feature_version == ms_cfg.source_versions.features,
                    )
                    .order_by(MarketFeature.available_at.asc())
                ).all()
            )
            return _FeatureLookup([(r[0], r[1]) for r in rows])

        base_lk = _load_lookup(instrument_id, timeframe)
        h1_lk = _load_lookup(instrument_id, "1h")
        d1_lk = _load_lookup(instrument_id, "1d")

        base_stale = ms_cfg.context_staleness_seconds.get(timeframe, 1800)
        h1_stale = ms_cfg.context_staleness_seconds.get("1h", 7200)
        d1_stale = ms_cfg.context_staleness_seconds.get("1d", 172800)

        def _feat_fn(ts: datetime) -> dict[str, Any] | None:
            return base_lk.get_as_of(ts, max_stale_seconds=base_stale)

        def _htf_ctx_fn(ts: datetime) -> str:
            h1 = h1_lk.get_as_of(ts, max_stale_seconds=h1_stale)
            d1 = d1_lk.get_as_of(ts, max_stale_seconds=d1_stale)
            if h1 and h1.get("ema_ribbon_alignment") in ("BULLISH", "BEARISH"):
                return str(h1["ema_ribbon_alignment"])
            if d1 and d1.get("ema_ribbon_alignment") in ("BULLISH", "BEARISH"):
                return str(d1["ema_ribbon_alignment"])
            return "UNCERTAIN"

        # Load Phase 5 confirmed patterns (lightweight projection)
        pat_rows = list(
            db.execute(
                select(DetectedPattern.available_at, DetectedPattern.pattern_name, DetectedPattern.direction, DetectedPattern.confirmed_at)
                .where(
                    DetectedPattern.instrument_id == instrument_id,
                    DetectedPattern.timeframe == timeframe,
                    DetectedPattern.pattern_version == ms_cfg.source_versions.candlestick_patterns,
                )
                .order_by(DetectedPattern.available_at.asc())
            ).all()
        )
        pat_avail = [r[0] for r in pat_rows]

        class _PatInfo:
            __slots__ = ("pattern_name", "direction", "confirmed_at")

            def __init__(self, n: str, d: str, c: datetime | None) -> None:
                self.pattern_name = n
                self.direction = d
                self.confirmed_at = c

        pat_objs = [_PatInfo(r[1], r[2], r[3]) for r in pat_rows]

        def _pat_lookup(ts: datetime) -> list[Any]:
            end_i = bisect_right(pat_avail, ts)
            start_i = max(0, end_i - 5)
            return [p for p in pat_objs[start_i:end_i] if p.confirmed_at is not None and p.confirmed_at <= ts]

        ms_res = run_market_structure_engine(
            bars=bars,
            instrument=inst.symbol,
            timeframe=timeframe,
            config=ms_cfg,
            feature_lookup=_feat_fn,
        )
        ms_counts = repo.persist_market_structure(instrument_id, timeframe, ms_res, ms_cfg, dataset_version)

        setups, setup_events = scan_intraday_setups(
            bars=bars,
            instrument=inst.symbol,
            timeframe=timeframe,
            config=st_cfg,
            feature_lookup=_feat_fn,
            htf_context_lookup=_htf_ctx_fn,
            structure_snapshots=ms_res.snapshots,
            structure_events=ms_res.events,
            confirmed_patterns_lookup=_pat_lookup,
            dataset_version=dataset_version,
        )
        written_setups = repo.persist_setups(instrument_id, timeframe, setups, setup_events, def_id_map, dataset_version)

        qual = audit_structure_and_setups_quality(
            bars=bars,
            timeframe=timeframe,
            ms_config=ms_cfg,
            setup_config=st_cfg,
            ms_result=ms_res,
            setups=setups,
            setup_events=setup_events,
            feature_lookup=_feat_fn,
            htf_context_lookup=_htf_ctx_fn,
            confirmed_patterns_lookup=_pat_lookup,
        )

        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        peak_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        now_utc = datetime.now(timezone.utc)

        if qual["quality_audit_status"] != "PASSED":
            # Roll back generated records so failed audits never publish invalid data
            db.rollback()
            err_msg = f"Phase 6 quality audit failed: {qual}"
            db.add(StructureQualityReport(job_id=ms_job.id, **qual))
            for j in (db.get(StructureDetectionJob, ms_job.id), db.get(SetupDetectionJob, st_job.id)):
                if j:
                    j.job_status = "FAILED"
                    j.error_details = err_msg
                    j.computation_duration = elapsed
                    j.peak_memory_mb = peak_mb
                    j.completed_at = now_utc
            db.commit()
            db.refresh(ms_job)
            db.refresh(st_job)
            return ms_job, st_job

        db.add(StructureQualityReport(job_id=ms_job.id, **qual))
        ms_job.processed_candles = len(bars)
        ms_job.swings_count = ms_counts["swings"]
        ms_job.events_count = ms_counts["events"]
        ms_job.zones_count = ms_counts["zones"]
        ms_job.computation_duration = elapsed
        ms_job.peak_memory_mb = peak_mb
        ms_job.job_status = "COMPLETED"
        ms_job.error_details = None
        ms_job.completed_at = now_utc

        st_job.processed_candles = len(bars)
        st_job.detected_setups_count = written_setups
        st_job.computation_duration = elapsed
        st_job.peak_memory_mb = peak_mb
        st_job.job_status = "COMPLETED"
        st_job.error_details = None
        st_job.completed_at = now_utc

        db.commit()
        db.refresh(ms_job)
        db.refresh(st_job)
        return ms_job, st_job
    except Exception as exc:
        db.rollback()
        now_utc = datetime.now(timezone.utc)
        for j in (db.get(StructureDetectionJob, ms_job.id), db.get(SetupDetectionJob, st_job.id)):
            if j:
                j.job_status = "FAILED"
                j.error_details = str(exc)
                j.completed_at = now_utc
        db.commit()
        raise
