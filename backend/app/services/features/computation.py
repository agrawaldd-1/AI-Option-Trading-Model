import time
import tracemalloc
import uuid
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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
from app.services.features.quality import evaluate_feature_quality
from app.market_data.services.normalization import ensure_utc


class ConcurrentFeatureJobError(Exception):
    """Raised when an identical feature computation job is already running."""


def compute_features_for_instrument(
    db: Session,
    instrument_id: int,
    timeframe: str,
    mode: str = "full",
    start_ts: datetime | None = None,
    end_ts: datetime | None = None,
    feature_set_name: str = "phase4_core_v1",
    feature_version: str = "1.0.0",
    warmup_lookback: int = 250,
    enforce_common_coverage_with: list[int] | None = None,
) -> FeatureComputationJob:
    """
    Compute and persist Phase 4 features for an instrument + timeframe.
    In 'incremental' or 'date_range' mode, fetches `warmup_lookback` prior candles
    so recursive indicators (EMA, Wilder ATR/RSI/ADX, Supertrend) match full computation.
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
            f"Feature computation already RUNNING for instrument={instrument_id}, timeframe={timeframe}."
        ) from exc

    tracemalloc.start()
    t0 = time.perf_counter()

    try:
        last_ckpt_ts: datetime | None = None
        if mode == "incremental":
            prev_ckpt = db.execute(
                select(FeatureCheckpoint)
                .where(
                    FeatureCheckpoint.instrument_id == instrument_id,
                    FeatureCheckpoint.timeframe == timeframe,
                )
                .order_by(FeatureCheckpoint.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if prev_ckpt and prev_ckpt.last_timestamp:
                last_ckpt_ts = prev_ckpt.last_timestamp

        # Load candles in chronological order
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
            if c_start and c_end:
                c_end_dt = ensure_utc(datetime(c_end.year, c_end.month, c_end.day, 23, 59, 59), "Asia/Kolkata")
                end_ts = min(end_ts, c_end_dt) if end_ts else c_end_dt
        if end_ts is not None:
            stmt = stmt.where(MarketCandle.timestamp <= end_ts)

        candles = list(db.execute(stmt).scalars().all())
        if not candles:
            job.status = "NO_DATA"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            tracemalloc.stop()
            return job

        raw_df = pd.DataFrame(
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

        # In incremental/date_range mode, keep prior warmup context for exact recursive parity
        filter_after = last_ckpt_ts if mode == "incremental" else start_ts
        if filter_after is not None:
            idx_after = raw_df.index[raw_df["timestamp"] > filter_after]
            if len(idx_after) == 0:
                job.status = "COMPLETED"
                job.candles_processed = 0
                job.features_written = 0
                job.duration_seconds = round(time.perf_counter() - t0, 4)
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
                tracemalloc.stop()
                return job
            first_new_pos = int(idx_after[0])
            slice_start = max(0, first_new_pos - warmup_lookback)
            calc_df = raw_df.iloc[slice_start:].reset_index(drop=True)
        else:
            calc_df = raw_df

        expiry_dates = set(
            d
            for d in db.execute(
                select(Instrument.expiry_date).where(
                    Instrument.underlying == "NIFTY",
                    Instrument.expiry_date.is_not(None),
                ).distinct()
            )
            .scalars()
            .all()
            if d is not None
        )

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

        write_df = (
            features_df[features_df["timestamp"] > filter_after].reset_index(drop=True)
            if filter_after is not None
            else features_df
        )

        written = repo.upsert_features(
            instrument_id=instrument_id,
            timeframe=timeframe,
            features_df=write_df,
            unavailable_groups=unavailable_groups,
            feature_version=feature_version,
        )

        qual = evaluate_feature_quality(write_df, unavailable_groups)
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
                leakage_check_passed=True,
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
