import time
import tracemalloc
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.market_data.services.normalization import ensure_utc
from app.models.features import (
    FeatureCheckpoint,
    FeatureComputationJob,
    FeatureQualityReport,
)
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.repositories.features import FeatureRepository
from app.services.features.alignment import get_common_date_coverage
from app.services.features.engine import compute_all_indicators_for_frame
from app.services.features.quality import (
    evaluate_feature_quality,
    verify_no_lookahead_leakage,
)


class ConcurrentFeatureJobError(Exception):
    """Raised when an identical feature computation job is already running."""


def recover_stale_feature_jobs(db: Session, max_age_minutes: int = 30) -> int:
    """Mark stale RUNNING feature jobs older than max_age_minutes as FAILED."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
    res = db.execute(
        update(FeatureComputationJob)
        .where(
            FeatureComputationJob.status == "RUNNING",
            FeatureComputationJob.started_at < cutoff,
        )
        .values(
            status="FAILED",
            error_message=f"Recovered stale RUNNING feature job older than {max_age_minutes}m",
            completed_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    return int(res.rowcount or 0)


def compute_features_for_instrument(
    db: Session,
    instrument_id: int,
    timeframe: str,
    mode: str = "full",
    start_ts: datetime | None = None,
    end_ts: datetime | None = None,
    feature_set_name: str = "phase4_core_v1",
    feature_version: str = "1.0.1",
    enforce_common_coverage_with: list[int] | None = None,
) -> FeatureComputationJob:
    """
    Compute and persist Phase 4 features for an instrument + timeframe.
    Always computes over full history up to end_ts so recursive indicators (EMA, Wilder,
    OBV, PWH/PWL, market structure) match 100% identically in incremental/date_range modes.
    """
    inst = db.get(Instrument, instrument_id)
    if inst is None:
        raise ValueError(f"Instrument {instrument_id} not found.")

    repo = FeatureRepository(db)
    repo.sync_definitions()
    repo.ensure_feature_set(name=feature_set_name, version=feature_version)

    batch_id = str(uuid.uuid4())
    job = FeatureComputationJob(
        batch_id=batch_id,
        feature_set_name=feature_set_name,
        feature_version=feature_version,
        mode=mode,
        instrument_id=instrument_id,
        timeframe=timeframe,
        status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    try:
        db.commit()
        db.refresh(job)
    except IntegrityError as exc:
        db.rollback()
        raise ConcurrentFeatureJobError(
            f"Feature computation already RUNNING for instrument={instrument_id}, timeframe={timeframe}, version={feature_version}."
        ) from exc

    tracemalloc.start()
    t0 = time.perf_counter()

    try:
        last_ckpt_ts: datetime | None = None
        if mode == "incremental":
            prev_ckpt = db.execute(
                select(FeatureCheckpoint)
                .join(FeatureComputationJob, FeatureCheckpoint.job_id == FeatureComputationJob.id)
                .where(
                    FeatureCheckpoint.instrument_id == instrument_id,
                    FeatureCheckpoint.timeframe == timeframe,
                    FeatureComputationJob.feature_version == feature_version,
                )
                .order_by(FeatureCheckpoint.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if prev_ckpt and prev_ckpt.last_timestamp:
                last_ckpt_ts = prev_ckpt.last_timestamp

        stmt = (
            select(MarketCandle)
            .where(
                MarketCandle.instrument_id == instrument_id,
                MarketCandle.timeframe == timeframe,
                MarketCandle.quality_status == "VALID",
            )
            .order_by(MarketCandle.timestamp.asc())
        )
        if enforce_common_coverage_with:
            c_start, c_end = get_common_date_coverage(
                db, [instrument_id, *enforce_common_coverage_with], timeframe=timeframe
            )
            if c_start is None or c_end is None:
                raise ValueError("No overlapping date coverage across specified instruments.")
            c_start_dt = ensure_utc(datetime(c_start.year, c_start.month, c_start.day, 0, 0, 0), "Asia/Kolkata")
            c_end_dt = ensure_utc(datetime(c_end.year, c_end.month, c_end.day, 23, 59, 59), "Asia/Kolkata")
            start_ts = max(start_ts, c_start_dt) if start_ts else c_start_dt
            end_ts = min(end_ts, c_end_dt) if end_ts else c_end_dt
            stmt = stmt.where(MarketCandle.timestamp >= c_start_dt)

        if end_ts is not None:
            stmt = stmt.where(MarketCandle.timestamp <= end_ts)

        candles = list(db.execute(stmt).scalars().all())
        if not candles:
            job.status = "NO_DATA"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            tracemalloc.stop()
            return job

        calc_df = pd.DataFrame(
            [
                {
                    "timestamp": c.timestamp,
                    "open": float(c.open),
                    "high": float(c.high),
                    "low": float(c.low),
                    "close": float(c.close),
                    "volume": int(c.volume),
                    "open_interest": c.open_interest,
                    "quality_status": c.quality_status,
                    "source_version": c.source_version,
                }
                for c in candles
            ]
        )

        filter_after = last_ckpt_ts if mode == "incremental" else None
        if filter_after is not None and (calc_df["timestamp"] <= filter_after).all():
            job.status = "COMPLETED"
            job.candles_processed = 0
            job.features_written = 0
            job.duration_seconds = round(time.perf_counter() - t0, 4)
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            tracemalloc.stop()
            return job

        expiry_dates = {
            d
            for d in db.execute(
                select(Instrument.expiry_date)
                .where(Instrument.underlying == "NIFTY", Instrument.expiry_date.is_not(None))
                .distinct()
            )
            .scalars()
            .all()
            if d is not None
        }

        lower_tf_df = None
        if timeframe in ("15m", "1h"):
            rows_5m = list(
                db.execute(
                    select(MarketCandle)
                    .where(
                        MarketCandle.instrument_id == instrument_id,
                        MarketCandle.timeframe == "5m",
                        MarketCandle.quality_status == "VALID",
                    )
                    .order_by(MarketCandle.timestamp.asc())
                )
                .scalars()
                .all()
            )
            if rows_5m:
                lower_tf_df = pd.DataFrame(
                    [
                        {
                            "timestamp": r.timestamp,
                            "open": float(r.open),
                            "high": float(r.high),
                            "low": float(r.low),
                            "close": float(r.close),
                            "volume": int(r.volume),
                        }
                        for r in rows_5m
                    ]
                )

        features_df, unavailable_groups = compute_all_indicators_for_frame(
            calc_df,
            timeframe=timeframe,
            expiry_dates=expiry_dates,
            contract_expiry=inst.expiry_date,
            lower_tf_df=lower_tf_df,
        )

        # Check cancellation before persisting
        db.refresh(job)
        if job.status == "CANCELLED":
            tracemalloc.stop()
            return job

        if filter_after is not None:
            write_df = features_df[features_df["timestamp"] > filter_after].reset_index(drop=True)
        elif mode == "date_range" and start_ts is not None:
            write_df = features_df[features_df["timestamp"] >= start_ts].reset_index(drop=True)
        else:
            write_df = features_df

        written = repo.upsert_features(
            instrument_id=instrument_id,
            timeframe=timeframe,
            features_df=write_df,
            unavailable_groups=unavailable_groups,
            feature_version=feature_version,
        )

        qual = evaluate_feature_quality(write_df, unavailable_groups)
        leakage_ok = verify_no_lookahead_leakage(
            calc_df=calc_df,
            timeframe=timeframe,
            full_features_df=features_df,
            expiry_dates=expiry_dates,
            contract_expiry=inst.expiry_date,
            lower_tf_df=lower_tf_df,
        )

        db.add(
            FeatureQualityReport(
                job_id=job.id,
                instrument_id=instrument_id,
                timeframe=timeframe,
                total_rows=qual["total_rows"],
                warmup_nan_rows=qual["warmup_nan_rows"],
                unexpected_nan_count=qual["unexpected_nan_count"],
                inf_count=qual["inf_count"],
                unavailable_feature_groups=qual["unavailable_feature_groups"],
                leakage_check_passed=leakage_ok,
            )
        )

        if not write_df.empty:
            last_row = write_df.iloc[-1]
            db.add(
                FeatureCheckpoint(
                    job_id=job.id,
                    instrument_id=instrument_id,
                    timeframe=timeframe,
                    last_timestamp=last_row["timestamp"].to_pydatetime(),
                    last_available_at=last_row["available_at"].to_pydatetime(),
                    processed_count=len(write_df),
                )
            )

        elapsed = max(time.perf_counter() - t0, 1e-6)
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        job.candles_processed = len(write_df)
        job.features_written = written
        job.duration_seconds = round(elapsed, 4)
        job.candles_per_second = round(len(write_df) / elapsed, 2)
        job.peak_memory_mb = round(peak_bytes / (1024 * 1024), 2)
        job.status = "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        if tracemalloc.is_tracing():
            tracemalloc.stop()
        db.rollback()
        persisted = db.get(FeatureComputationJob, job.id)
        if persisted:
            persisted.status = "FAILED"
            persisted.error_message = str(exc)
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
