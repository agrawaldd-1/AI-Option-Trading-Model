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
from app.models.patterns import PatternDetectionJob, PatternQualityReport
from app.repositories.patterns import PatternRepository
from app.services.patterns.configuration import CandlestickConfig, load_candlestick_config
from app.services.patterns.engine import scan_candlestick_patterns
from app.services.patterns.geometry import CandleBar
from app.services.patterns.quality import audit_pattern_quality
from app.services.patterns.validation import is_valid_candle_bar


class ConcurrentPatternJobError(Exception):
    """Raised when an identical pattern replay job is already RUNNING."""


class _FeatureLookup:
    """Point-in-time O(log N) backward lookup by available_at."""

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


def run_historical_pattern_replay(
    db: Session,
    instrument_id: int,
    timeframe: str,
    config: CandlestickConfig | None = None,
) -> PatternDetectionJob:
    """Run chronological historical candlestick replay and persist detections + lifecycle events."""
    cfg = config or load_candlestick_config()
    inst = db.get(Instrument, instrument_id)
    if inst is None:
        raise ValueError(f"Instrument {instrument_id} not found.")

    repo = PatternRepository(db)
    def_id_map = repo.sync_definitions(cfg)

    batch_id = str(uuid.uuid4())
    job = PatternDetectionJob(
        batch_id=batch_id,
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
        raise ConcurrentPatternJobError(
            f"Pattern replay already RUNNING for instrument={instrument_id}, timeframe={timeframe}."
        ) from exc

    t0 = time.perf_counter()

    try:
        candle_rows = list(
            db.execute(
                select(MarketCandle)
                .where(
                    MarketCandle.instrument_id == instrument_id,
                    MarketCandle.timeframe == timeframe,
                    MarketCandle.quality_status == "VALID",
                )
                .order_by(MarketCandle.timestamp.asc())
            )
            .scalars()
            .all()
        )
        raw_bars = [
            CandleBar(
                timestamp=c.timestamp,
                candle_close_time=_candle_close_time(c.timestamp, timeframe, c.source_version),
                open=float(c.open),
                high=float(c.high),
                low=float(c.low),
                close=float(c.close),
                volume=int(c.volume),
                quality_status=c.quality_status,
                source_version=c.source_version,
            )
            for c in candle_rows
        ]
        bars = [b for b in raw_bars if is_valid_candle_bar(b, timeframe)]
        rejected_candles = len(raw_bars) - len(bars)

        # Load Phase 4 v1.0.1 context features strictly by feature_version (lightweight tuple projection)
        def _load_lookup(iid: int, tf: str) -> _FeatureLookup:
            feats = list(
                db.execute(
                    select(MarketFeature.available_at, MarketFeature.features_json)
                    .where(
                        MarketFeature.instrument_id == iid,
                        MarketFeature.timeframe == tf,
                        MarketFeature.feature_version == cfg.feature_version,
                    )
                    .order_by(MarketFeature.available_at.asc())
                )
                .all()
            )
            return _FeatureLookup([(r[0], r[1]) for r in feats])

        base_lk = _load_lookup(instrument_id, timeframe)
        h1_lk = _load_lookup(instrument_id, "1h")
        d1_lk = _load_lookup(instrument_id, "1d")
        vix_inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:INDIAVIX").limit(1)).scalar_one_or_none()
        vix_lk = _load_lookup(vix_inst.id, timeframe) if vix_inst else None
        max_stale = cfg.context_thresholds.max_feature_staleness_seconds.get(timeframe, 1800)

        def _ctx_provider(avail_ts: datetime) -> tuple[Any, Any, Any, Any]:
            return (
                base_lk.get_as_of(avail_ts, max_stale_seconds=max_stale),
                h1_lk.get_as_of(avail_ts),
                d1_lk.get_as_of(avail_ts),
                vix_lk.get_as_of(avail_ts) if vix_lk else None,
            )

        patterns, events = scan_candlestick_patterns(
            bars=bars,
            instrument=inst.symbol,
            timeframe=timeframe,
            config=cfg,
            context_provider=_ctx_provider,
        )

        written = repo.upsert_detections_and_events(
            instrument_id=instrument_id,
            timeframe=timeframe,
            patterns=patterns,
            events=events,
            def_id_map=def_id_map,
        )

        qual = audit_pattern_quality(
            bars=bars,
            timeframe=timeframe,
            config=cfg,
            full_patterns=patterns,
            full_events=events,
            rejected_candles=rejected_candles,
            context_provider=_ctx_provider,
        )
        db.add(PatternQualityReport(job_id=job.id, **qual))

        elapsed = max(time.perf_counter() - t0, 1e-6)
        peak_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)

        job.processed_candles = len(bars)
        job.detected_patterns_count = written
        job.computation_duration = round(elapsed, 4)
        job.peak_memory_mb = peak_mb
        if qual["quality_audit_status"] != "PASSED":
            job.job_status = "FAILED"
            job.error_details = f"Pattern quality audit failed: {qual}"
        else:
            job.job_status = "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        db.rollback()
        persisted = db.get(PatternDetectionJob, job.id)
        if persisted:
            persisted.job_status = "FAILED"
            persisted.error_details = str(exc)
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
