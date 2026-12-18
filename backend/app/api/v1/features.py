from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.models.features import (
    FeatureCheckpoint,
    FeatureComputationJob,
    FeatureDefinition,
    FeatureQualityReport,
    MarketFeature,
)
from app.repositories.features import FeatureRepository
from app.services.features.computation import (
    ConcurrentFeatureJobError,
    compute_features_for_instrument,
)

router = APIRouter(prefix="/features", tags=["Features"])


class ComputeFeaturesRequest(BaseModel):
    instrument_id: int = Field(ge=1)
    timeframe: SupportedTimeframe = "5m"
    mode: str = Field(default="incremental", pattern="^(full|date_range|incremental)$")
    start_ts: datetime | None = None
    end_ts: datetime | None = None
    feature_set_name: str = "phase4_core_v1"
    feature_version: str = "1.0.0"


def _bg_compute_task(req: ComputeFeaturesRequest) -> None:
    db = SessionLocal()
    try:
        compute_features_for_instrument(
            db=db,
            instrument_id=req.instrument_id,
            timeframe=req.timeframe,
            mode=req.mode,
            start_ts=req.start_ts,
            end_ts=req.end_ts,
            feature_set_name=req.feature_set_name,
            feature_version=req.feature_version,
        )
    except Exception:
        pass
    finally:
        db.close()


@router.get("/definitions")
def get_feature_definitions(db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = FeatureRepository(db)
    repo.sync_definitions()
    defs = list(db.execute(select(FeatureDefinition).order_by(FeatureDefinition.category, FeatureDefinition.indicator_id)).scalars().all())
    return {
        "count": len(defs),
        "items": [
            {
                "id": d.id,
                "indicator_id": d.indicator_id,
                "name": d.name,
                "category": d.category,
                "version": d.version,
                "warmup_periods": d.warmup_periods,
                "supported_timeframes": d.supported_timeframes,
                "output_fields": d.output_fields,
                "requires_volume": d.requires_volume,
            }
            for d in defs
        ],
    }


@router.get("/coverage")
def get_feature_coverage(db: Session = Depends(get_db)) -> dict[str, Any]:
    total = db.execute(select(func.count(MarketFeature.id))).scalar_one()
    rows = db.execute(
        select(
            MarketFeature.instrument_id,
            MarketFeature.timeframe,
            MarketFeature.feature_version,
            func.count(MarketFeature.id),
            func.min(MarketFeature.timestamp),
            func.max(MarketFeature.timestamp),
        ).group_by(
            MarketFeature.instrument_id,
            MarketFeature.timeframe,
            MarketFeature.feature_version,
        )
    ).all()
    return {
        "total_feature_rows": int(total),
        "groups": [
            {
                "instrument_id": r[0],
                "timeframe": r[1],
                "feature_version": r[2],
                "row_count": int(r[3]),
                "earliest": r[4].isoformat() if r[4] else None,
                "latest": r[5].isoformat() if r[5] else None,
            }
            for r in rows
        ],
    }


@router.get("/quality")
def get_feature_quality_reports(
    limit: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(
        db.execute(select(FeatureQualityReport).order_by(FeatureQualityReport.id.desc()).limit(limit))
        .scalars()
        .all()
    )
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "instrument_id": r.instrument_id,
                "timeframe": r.timeframe,
                "total_rows": r.total_rows,
                "warmup_nan_rows": r.warmup_nan_rows,
                "unexpected_nan_count": r.unexpected_nan_count,
                "inf_count": r.inf_count,
                "unavailable_feature_groups": r.unavailable_feature_groups,
                "leakage_check_passed": r.leakage_check_passed,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/compute", status_code=status.HTTP_202_ACCEPTED)
def trigger_feature_computation(
    req: ComputeFeaturesRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute(
        select(FeatureComputationJob).where(
            FeatureComputationJob.instrument_id == req.instrument_id,
            FeatureComputationJob.timeframe == req.timeframe,
            FeatureComputationJob.feature_version == req.feature_version,
            FeatureComputationJob.status == "RUNNING",
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Feature job already RUNNING (job_id={existing.id}).",
        )
    background_tasks.add_task(_bg_compute_task, req)
    return {
        "accepted": True,
        "instrument_id": req.instrument_id,
        "timeframe": req.timeframe,
        "mode": req.mode,
    }


@router.get("/jobs")
def list_feature_jobs(
    limit: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    jobs = list(
        db.execute(select(FeatureComputationJob).order_by(FeatureComputationJob.id.desc()).limit(limit))
        .scalars()
        .all()
    )
    return {
        "count": len(jobs),
        "items": [
            {
                "id": j.id,
                "batch_id": j.batch_id,
                "instrument_id": j.instrument_id,
                "timeframe": j.timeframe,
                "mode": j.mode,
                "status": j.status,
                "candles_processed": j.candles_processed,
                "features_written": j.features_written,
                "duration_seconds": j.duration_seconds,
                "candles_per_second": j.candles_per_second,
                "peak_memory_mb": j.peak_memory_mb,
                "error_message": j.error_message,
                "started_at": j.started_at.isoformat(),
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            }
            for j in jobs
        ],
    }


@router.get("/jobs/{job_id}")
def get_feature_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(FeatureComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Feature job not found.")
    return {
        "id": j.id,
        "batch_id": j.batch_id,
        "instrument_id": j.instrument_id,
        "timeframe": j.timeframe,
        "mode": j.mode,
        "status": j.status,
        "candles_processed": j.candles_processed,
        "features_written": j.features_written,
        "duration_seconds": j.duration_seconds,
        "candles_per_second": j.candles_per_second,
        "peak_memory_mb": j.peak_memory_mb,
        "error_message": j.error_message,
        "started_at": j.started_at.isoformat(),
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
    }


@router.post("/jobs/{job_id}/cancel")
def cancel_feature_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(FeatureComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Feature job not found.")
    if j.status == "RUNNING":
        j.status = "CANCELLED"
        j.completed_at = datetime.now(timezone.utc)
        ckpt = db.execute(
            select(FeatureCheckpoint).where(FeatureCheckpoint.job_id == job_id)
        ).scalar_one_or_none()
        if ckpt:
            ckpt.cancel_requested = True
        db.commit()
    return {"id": j.id, "status": j.status}


@router.post("/jobs/{job_id}/resume", status_code=status.HTTP_202_ACCEPTED)
def resume_feature_job(
    job_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    j = db.get(FeatureComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Feature job not found.")
    req = ComputeFeaturesRequest(
        instrument_id=j.instrument_id,
        timeframe=j.timeframe,  # type: ignore[arg-type]
        mode="incremental",
        feature_set_name=j.feature_set_name,
        feature_version=j.feature_version,
    )
    background_tasks.add_task(_bg_compute_task, req)
    return {"accepted": True, "resumed_from_job_id": job_id}
