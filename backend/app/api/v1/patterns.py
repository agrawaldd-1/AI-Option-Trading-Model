from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.models.instrument import Instrument
from app.models.patterns import (
    DetectedPattern,
    PatternDefinitionModel,
    PatternDetectionJob,
    PatternLifecycleEvent,
    PatternQualityReport,
)
from app.repositories.patterns import PatternRepository
from app.services.patterns.candlestick import *  # noqa: F401, F403 - registers all 23 detectors
from app.services.patterns.configuration import load_candlestick_config
from app.services.patterns.historical_replay import run_historical_pattern_replay
from app.services.patterns.registry import PATTERN_REGISTRY

router = APIRouter(prefix="/patterns", tags=["Candlestick Patterns"])


class PatternComputeRequest(BaseModel):
    instrument_id: int = Field(ge=1)
    timeframe: SupportedTimeframe = "5m"


def _bg_pattern_task(req: PatternComputeRequest) -> None:
    db = SessionLocal()
    try:
        run_historical_pattern_replay(db=db, instrument_id=req.instrument_id, timeframe=req.timeframe)
    except Exception:
        pass
    finally:
        db.close()


def _serialize_pattern(
    p: DetectedPattern,
    status_override: str | None = None,
) -> dict[str, Any]:
    return {
        "id": p.id,
        "instrument_id": p.instrument_id,
        "timeframe": p.timeframe,
        "pattern_name": p.pattern_name,
        "direction": p.direction,
        "pattern_version": p.pattern_version,
        "feature_version": p.feature_version,
        "config_hash": getattr(p, "config_hash", ""),
        "pattern_start_timestamp": p.pattern_start_timestamp.isoformat(),
        "pattern_end_timestamp": p.pattern_end_timestamp.isoformat(),
        "detected_at": p.detected_at.isoformat(),
        "available_at": p.available_at.isoformat(),
        "pattern_high": float(p.pattern_high),
        "pattern_low": float(p.pattern_low),
        "confirmation_level": float(p.confirmation_level),
        "invalidation_level": float(p.invalidation_level),
        "context_status": p.context_status,
        "confirmation_status": status_override or p.confirmation_status,
        "breakout_direction": getattr(p, "breakout_direction", None)
        if (status_override is None or status_override == "CONFIRMED")
        else None,
        "confirmed_at": p.confirmed_at.isoformat() if (status_override is None or status_override == "CONFIRMED") and p.confirmed_at else None,
        "invalidated_at": p.invalidated_at.isoformat() if (status_override is None or status_override == "INVALIDATED") and p.invalidated_at else None,
        "geometry_score": p.geometry_score,
        "confidence_probability": p.confidence_probability,
        "data_quality": p.data_quality,
        "evidence": p.evidence_json,
    }


@router.get("/definitions")
def get_pattern_definitions(
    direction: str | None = None,
) -> dict[str, Any]:
    cfg = load_candlestick_config()
    defs = PATTERN_REGISTRY.list_definitions(direction=direction)
    items = [
        {
            "pattern_name": d["pattern_name"],
            "pattern_family": d["pattern_family"],
            "direction": d["direction"],
            "required_candles": d["required_candles"],
            "version": d["version"],
            "description": d["description"],
            "enabled": cfg.patterns[d["pattern_name"]].enabled if d["pattern_name"] in cfg.patterns else True,
        }
        for d in defs
    ]
    return {
        "version": cfg.version,
        "feature_version": cfg.feature_version,
        "config_hash": cfg.config_hash,
        "count": len(items),
        "items": items,
    }


@router.get("/active")
def get_active_patterns(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "5m",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")

    stmt = select(DetectedPattern).where(
        DetectedPattern.instrument_id == inst.id,
        DetectedPattern.timeframe == timeframe,
    )
    if as_of_timestamp is not None:
        stmt = stmt.where(DetectedPattern.available_at <= as_of_timestamp)
        rows = list(db.execute(stmt.order_by(DetectedPattern.pattern_end_timestamp.desc())).scalars().all())
    else:
        stmt = stmt.where(DetectedPattern.confirmation_status == "PENDING_CONFIRMATION")
        rows = list(db.execute(stmt.order_by(DetectedPattern.pattern_end_timestamp.desc()).limit(limit)).scalars().all())

    repo = PatternRepository(db)
    status_map = repo.reconstruct_status_as_of(rows, as_of_timestamp)
    items = [
        _serialize_pattern(r, status_override=status_map[r.id])
        for r in rows
        if status_map[r.id] == "PENDING_CONFIRMATION"
    ][:limit]
    return {"symbol": symbol, "timeframe": timeframe, "count": len(items), "items": items}


@router.get("/history")
def get_pattern_history(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe | None = None,
    pattern_name: str | None = None,
    direction: str | None = None,
    confirmation_status: str | None = None,
    pattern_version: str | None = None,
    feature_version: str | None = None,
    start_ts: datetime | None = None,
    end_ts: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")

    stmt = select(DetectedPattern).where(DetectedPattern.instrument_id == inst.id)
    if timeframe:
        stmt = stmt.where(DetectedPattern.timeframe == timeframe)
    if pattern_name:
        stmt = stmt.where(DetectedPattern.pattern_name == pattern_name.upper())
    if direction:
        stmt = stmt.where(DetectedPattern.direction == direction.upper())
    if confirmation_status and as_of_timestamp is None:
        stmt = stmt.where(DetectedPattern.confirmation_status == confirmation_status.upper())
    if pattern_version:
        stmt = stmt.where(DetectedPattern.pattern_version == pattern_version)
    if feature_version:
        stmt = stmt.where(DetectedPattern.feature_version == feature_version)
    if start_ts:
        stmt = stmt.where(DetectedPattern.pattern_end_timestamp >= start_ts)
    if end_ts:
        stmt = stmt.where(DetectedPattern.pattern_end_timestamp <= end_ts)
    if as_of_timestamp:
        stmt = stmt.where(DetectedPattern.available_at <= as_of_timestamp)

    if confirmation_status and as_of_timestamp is not None:
        # Filter by reconstructed point-in-time status BEFORE applying offset/limit pagination
        all_rows = list(db.execute(stmt.order_by(DetectedPattern.pattern_end_timestamp.desc())).scalars().all())
        status_map = PatternRepository(db).reconstruct_status_as_of(all_rows, as_of_timestamp)
        target_status = confirmation_status.upper()
        filtered = [
            _serialize_pattern(r, status_override=status_map[r.id])
            for r in all_rows
            if status_map[r.id] == target_status
        ]
        items = filtered[offset : offset + limit]
    else:
        rows = list(
            db.execute(stmt.order_by(DetectedPattern.pattern_end_timestamp.desc()).limit(limit).offset(offset))
            .scalars()
            .all()
        )
        status_map = PatternRepository(db).reconstruct_status_as_of(rows, as_of_timestamp)
        items = [_serialize_pattern(r, status_override=status_map[r.id]) for r in rows]
    return {"symbol": symbol, "count": len(items), "items": items}


@router.get("/statistics")
def get_pattern_statistics(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")

    base_filter = [DetectedPattern.instrument_id == inst.id]
    if timeframe:
        base_filter.append(DetectedPattern.timeframe == timeframe)

    total = db.execute(select(func.count(DetectedPattern.id)).where(*base_filter)).scalar_one()
    by_dir = db.execute(
        select(DetectedPattern.direction, func.count(DetectedPattern.id))
        .where(*base_filter)
        .group_by(DetectedPattern.direction)
    ).all()
    by_status = db.execute(
        select(DetectedPattern.confirmation_status, func.count(DetectedPattern.id))
        .where(*base_filter)
        .group_by(DetectedPattern.confirmation_status)
    ).all()
    by_ctx = db.execute(
        select(DetectedPattern.context_status, func.count(DetectedPattern.id))
        .where(*base_filter)
        .group_by(DetectedPattern.context_status)
    ).all()

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "total_detected": int(total),
        "by_direction": {r[0]: int(r[1]) for r in by_dir},
        "by_status": {r[0]: int(r[1]) for r in by_status},
        "by_context": {r[0]: int(r[1]) for r in by_ctx},
    }


@router.get("/coverage")
def get_pattern_coverage(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.execute(
        select(
            DetectedPattern.instrument_id,
            DetectedPattern.timeframe,
            DetectedPattern.pattern_version,
            DetectedPattern.feature_version,
            func.count(DetectedPattern.id),
            func.min(DetectedPattern.pattern_end_timestamp),
            func.max(DetectedPattern.pattern_end_timestamp),
        ).group_by(
            DetectedPattern.instrument_id,
            DetectedPattern.timeframe,
            DetectedPattern.pattern_version,
            DetectedPattern.feature_version,
        )
    ).all()
    return {
        "groups": [
            {
                "instrument_id": r[0],
                "timeframe": r[1],
                "pattern_version": r[2],
                "feature_version": r[3],
                "count": int(r[4]),
                "earliest": r[5].isoformat() if r[5] else None,
                "latest": r[6].isoformat() if r[6] else None,
            }
            for r in rows
        ]
    }


@router.get("/quality")
def get_pattern_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(
        db.execute(select(PatternQualityReport).order_by(PatternQualityReport.id.desc()).limit(25))
        .scalars()
        .all()
    )
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "total_processed_candles": r.total_processed_candles,
                "rejected_candles": r.rejected_candles,
                "duplicate_detections": r.duplicate_detections,
                "detection_timestamp_violations": r.detection_timestamp_violations,
                "confirmation_timestamp_violations": r.confirmation_timestamp_violations,
                "prefix_parity_passed": r.prefix_parity_passed,
                "quality_audit_status": r.quality_audit_status,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.get("/jobs")
def get_pattern_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(
        db.execute(select(PatternDetectionJob).order_by(PatternDetectionJob.id.desc()).limit(25))
        .scalars()
        .all()
    )
    return {
        "count": len(rows),
        "items": [
            {
                "id": j.id,
                "batch_id": j.batch_id,
                "instrument_id": j.instrument_id,
                "timeframe": j.timeframe,
                "configuration_version": j.configuration_version,
                "status": j.job_status,
                "processed_candles": j.processed_candles,
                "detected_patterns_count": j.detected_patterns_count,
                "computation_duration": j.computation_duration,
                "peak_memory_mb": j.peak_memory_mb,
                "started_at": j.started_at.isoformat(),
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            }
            for j in rows
        ],
    }


@router.post("/compute", status_code=status.HTTP_202_ACCEPTED)
def trigger_pattern_computation(
    req: PatternComputeRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute(
        select(PatternDetectionJob).where(
            PatternDetectionJob.instrument_id == req.instrument_id,
            PatternDetectionJob.timeframe == req.timeframe,
            PatternDetectionJob.job_status == "RUNNING",
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Pattern job already RUNNING (id={existing.id}).")
    background_tasks.add_task(_bg_pattern_task, req)
    return {"accepted": True, "instrument_id": req.instrument_id, "timeframe": req.timeframe}


@router.get("/{pattern_id}")
def get_pattern_detail(
    pattern_id: int,
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    pat = db.get(DetectedPattern, pattern_id)
    if pat is None:
        raise HTTPException(status_code=404, detail="Pattern not found.")
    if as_of_timestamp is not None and pat.available_at > as_of_timestamp:
        raise HTTPException(status_code=404, detail="Pattern not yet available at as_of_timestamp.")

    ev_stmt = select(PatternLifecycleEvent).where(PatternLifecycleEvent.pattern_id == pattern_id)
    if as_of_timestamp is not None:
        ev_stmt = ev_stmt.where(PatternLifecycleEvent.available_at <= as_of_timestamp)
    ev_rows = list(db.execute(ev_stmt.order_by(PatternLifecycleEvent.available_at.asc())).scalars().all())
    status_map = PatternRepository(db).reconstruct_status_as_of([pat], as_of_timestamp)

    return {
        **_serialize_pattern(pat, status_override=status_map[pat.id]),
        "lifecycle_events": [
            {
                "event_type": e.event_type,
                "event_timestamp": e.event_timestamp.isoformat(),
                "available_at": e.available_at.isoformat(),
                "previous_status": e.previous_status,
                "new_status": e.new_status,
                "evidence": e.event_evidence,
            }
            for e in ev_rows
        ],
    }
