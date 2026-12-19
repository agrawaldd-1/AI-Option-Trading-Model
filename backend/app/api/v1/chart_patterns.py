from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.services.chart_patterns  # noqa: F401
from app.db.session import SessionLocal, get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.models.chart_patterns import (
    ChartPatternAnchor,
    ChartPatternBoundary,
    ChartPatternDetectionJob,
    ChartPatternLifecycleEvent,
    ChartPatternQualityReport,
    DetectedChartPattern,
)
from app.models.instrument import Instrument
from app.repositories.chart_patterns import ChartPatternRepository
from app.services.chart_patterns.configuration import load_chart_patterns_config
from app.services.chart_patterns.historical_replay import run_chart_pattern_historical_replay
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY

router = APIRouter(prefix="/chart-patterns", tags=["Chart Patterns"])


class ChartPatternComputeRequest(BaseModel):
    instrument_id: int = Field(ge=1)
    timeframe: SupportedTimeframe = "15m"


def _bg_cp_task(req: ChartPatternComputeRequest) -> None:
    db = SessionLocal()
    try:
        run_chart_pattern_historical_replay(db=db, instrument_id=req.instrument_id, timeframe=req.timeframe)
    except Exception:
        pass
    finally:
        db.close()


def _serialize_cp(
    p: DetectedChartPattern,
    recon: dict[str, Any] | None = None,
    anchors: list[ChartPatternAnchor] | None = None,
    boundaries: list[ChartPatternBoundary] | None = None,
) -> dict[str, Any]:
    eff_status = recon["status"] if recon else p.status
    eff_bdir = recon["breakout_direction"] if recon else p.breakout_direction
    eff_retest = recon["retest_status"] if recon else p.retest_status
    eff_conf = recon["confirmed_at"] if recon else p.confirmed_at
    eff_inv = recon["invalidated_at"] if recon else p.invalidated_at
    eff_exp = recon["expired_at"] if recon else p.expired_at
    eff_b_ts = recon["breakout_timestamp"] if recon else p.breakout_timestamp
    eff_ref = recon["reference_boundary"] if recon else (float(p.reference_boundary) if p.reference_boundary is not None else None)
    eff_inv_lvl = recon["invalidation_level"] if recon else (float(p.invalidation_level) if p.invalidation_level is not None else None)
    anchor_ts_by_idx = {a.bar_index: a.pivot_timestamp for a in (anchors or [])}
    return {
        "id": p.id,
        "pattern_uid": p.pattern_uid,
        "pattern_type": p.pattern_type,
        "category": p.category,
        "instrument_id": p.instrument_id,
        "timeframe": p.timeframe,
        "direction_hypothesis": p.direction_hypothesis,
        "status": eff_status,
        "formation_start": p.formation_start.isoformat(),
        "formation_end": p.formation_end.isoformat(),
        "detected_at": p.detected_at.isoformat(),
        "available_at": p.available_at.isoformat(),
        "confirmed_at": eff_conf.isoformat() if eff_conf else None,
        "invalidated_at": eff_inv.isoformat() if eff_inv else None,
        "expired_at": eff_exp.isoformat() if eff_exp else None,
        "breakout_timestamp": eff_b_ts.isoformat() if eff_b_ts else None,
        "breakout_direction": eff_bdir,
        "retest_status": eff_retest,
        "reference_boundary": eff_ref,
        "invalidation_level": eff_inv_lvl,
        "pattern_height": p.pattern_height,
        "geometry_score": p.geometry_score,
        "confidence_probability": None,
        "volume_confirmation_status": p.volume_confirmation_status,
        "evidence": p.evidence_json,
        "conflicting_evidence": p.conflicting_evidence_json,
        "pattern_version": p.pattern_version,
        "feature_version": p.feature_version,
        "structure_version": p.structure_version,
        "dataset_version": p.dataset_version,
        "anchors": [
            {
                "role": a.role,
                "swing_uid": a.swing_uid,
                "swing_type": a.swing_type,
                "price": float(a.price),
                "bar_index": a.bar_index,
                "pivot_timestamp": a.pivot_timestamp.isoformat(),
                "available_at": a.available_at.isoformat(),
            }
            for a in (anchors or [])
        ],
        "boundaries": [
            {
                "boundary_name": b.boundary_name,
                "slope": b.slope,
                "intercept": b.intercept,
                "start_bar_index": b.start_bar_index,
                "end_bar_index": b.end_bar_index,
                "start_timestamp": anchor_ts_by_idx.get(b.start_bar_index, p.formation_start).isoformat(),
                "end_timestamp": anchor_ts_by_idx.get(b.end_bar_index, p.formation_end).isoformat(),
                "start_price": float(b.start_price),
                "end_price": float(b.end_price),
                "touches": b.touches,
            }
            for b in (boundaries or [])
        ],
    }


@router.get("/definitions")
def get_chart_pattern_definitions(category: str | None = None) -> dict[str, Any]:
    cfg = load_chart_patterns_config()
    defs = CHART_PATTERN_REGISTRY.list_definitions(category=category)
    return {
        "version": cfg.version,
        "feature_version": cfg.source_versions.features,
        "structure_version": cfg.source_versions.market_structure,
        "configuration_hash": cfg.config_hash,
        "count": len(defs),
        "items": [
            {
                **d,
                "enabled": cfg.patterns[d["pattern_type"]].enabled if d["pattern_type"] in cfg.patterns else True,
            }
            for d in defs
        ],
    }


@router.get("/active")
def get_active_chart_patterns(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "15m",
    pattern_version: str = "1.0.1",
    structure_version: str = "1.0.1",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")

    stmt = select(DetectedChartPattern).where(
        DetectedChartPattern.instrument_id == inst.id,
        DetectedChartPattern.timeframe == timeframe,
        DetectedChartPattern.pattern_version == pattern_version,
        DetectedChartPattern.structure_version == structure_version,
    )
    if as_of_timestamp is not None:
        stmt = stmt.where(DetectedChartPattern.available_at <= as_of_timestamp)
        rows = list(db.execute(stmt.order_by(DetectedChartPattern.detected_at.desc())).scalars().all())
    else:
        stmt = stmt.where(DetectedChartPattern.status == "PENDING_CONFIRMATION")
        rows = list(db.execute(stmt.order_by(DetectedChartPattern.detected_at.desc()).limit(limit)).scalars().all())

    rmap = ChartPatternRepository(db).reconstruct_as_of(rows, as_of_timestamp)
    items = [_serialize_cp(r, recon=rmap[r.id]) for r in rows if rmap[r.id]["status"] == "PENDING_CONFIRMATION"][:limit]
    return {"symbol": symbol, "timeframe": timeframe, "count": len(items), "items": items}


@router.get("/history")
def get_chart_pattern_history(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe | None = None,
    pattern_type: str | None = None,
    direction: str | None = None,
    status: str | None = None,
    pattern_version: str = "1.0.1",
    structure_version: str = "1.0.1",
    dataset_version: str | None = None,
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

    stmt = select(DetectedChartPattern).where(
        DetectedChartPattern.instrument_id == inst.id,
        DetectedChartPattern.pattern_version == pattern_version,
        DetectedChartPattern.structure_version == structure_version,
    )
    if timeframe:
        stmt = stmt.where(DetectedChartPattern.timeframe == timeframe)
    if pattern_type:
        stmt = stmt.where(DetectedChartPattern.pattern_type == pattern_type.upper())
    if direction:
        stmt = stmt.where(DetectedChartPattern.direction_hypothesis == direction.upper())
    if dataset_version:
        stmt = stmt.where(DetectedChartPattern.dataset_version == dataset_version)
    if start_ts:
        stmt = stmt.where(DetectedChartPattern.detected_at >= start_ts)
    if end_ts:
        stmt = stmt.where(DetectedChartPattern.detected_at <= end_ts)

    if as_of_timestamp is not None:
        stmt = stmt.where(DetectedChartPattern.available_at <= as_of_timestamp)
        all_rows = list(db.execute(stmt.order_by(DetectedChartPattern.detected_at.desc())).scalars().all())
        rmap = ChartPatternRepository(db).reconstruct_as_of(all_rows, as_of_timestamp)
        if status:
            target = status.upper()
            all_rows = [r for r in all_rows if rmap[r.id]["status"] == target]
        rows = all_rows[offset : offset + limit]
    else:
        if status:
            stmt = stmt.where(DetectedChartPattern.status == status.upper())
        rows = list(db.execute(stmt.order_by(DetectedChartPattern.detected_at.desc()).limit(limit).offset(offset)).scalars().all())
        rmap = {r.id: None for r in rows}  # type: ignore[assignment]

    return {"symbol": symbol, "count": len(rows), "items": [_serialize_cp(r, recon=rmap[r.id]) for r in rows]}


@router.get("/statistics")
def get_chart_pattern_statistics(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe | None = None,
    pattern_version: str = "1.0.1",
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")

    flt = [DetectedChartPattern.instrument_id == inst.id, DetectedChartPattern.pattern_version == pattern_version]
    if timeframe:
        flt.append(DetectedChartPattern.timeframe == timeframe)

    if as_of_timestamp is not None:
        flt.append(DetectedChartPattern.available_at <= as_of_timestamp)
        rows = list(db.execute(select(DetectedChartPattern).where(*flt)).scalars().all())
        rmap = ChartPatternRepository(db).reconstruct_as_of(rows, as_of_timestamp)
        by_status_map: dict[str, int] = {}
        by_type_map: dict[str, int] = {}
        for r in rows:
            st = rmap[r.id]["status"]
            by_status_map[st] = by_status_map.get(st, 0) + 1
            by_type_map[r.pattern_type] = by_type_map.get(r.pattern_type, 0) + 1
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "pattern_version": pattern_version,
            "total_detected": len(rows),
            "by_status": by_status_map,
            "by_type": by_type_map,
        }

    total = db.execute(select(func.count(DetectedChartPattern.id)).where(*flt)).scalar_one()
    by_status = db.execute(select(DetectedChartPattern.status, func.count(DetectedChartPattern.id)).where(*flt).group_by(DetectedChartPattern.status)).all()
    by_type = db.execute(select(DetectedChartPattern.pattern_type, func.count(DetectedChartPattern.id)).where(*flt).group_by(DetectedChartPattern.pattern_type)).all()
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "pattern_version": pattern_version,
        "total_detected": int(total),
        "by_status": {r[0]: int(r[1]) for r in by_status},
        "by_type": {r[0]: int(r[1]) for r in by_type},
    }


@router.get("/quality")
def get_chart_pattern_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(ChartPatternQualityReport).order_by(ChartPatternQualityReport.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "total_processed_candles": r.total_processed_candles,
                "duplicate_patterns": r.duplicate_patterns,
                "timestamp_violations": r.timestamp_violations,
                "prefix_parity_passed": r.prefix_parity_passed,
                "quality_audit_status": r.quality_audit_status,
            }
            for r in rows
        ],
    }


@router.get("/jobs")
def get_chart_pattern_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(ChartPatternDetectionJob).order_by(ChartPatternDetectionJob.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "batch_id": r.batch_id,
                "instrument_id": r.instrument_id,
                "timeframe": r.timeframe,
                "status": r.job_status,
                "processed_candles": r.processed_candles,
                "detected_patterns_count": r.detected_patterns_count,
                "computation_duration": r.computation_duration,
                "peak_memory_mb": r.peak_memory_mb,
            }
            for r in rows
        ],
    }


@router.get("/jobs/{job_id}")
def get_chart_pattern_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(ChartPatternDetectionJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {
        "id": j.id,
        "batch_id": j.batch_id,
        "instrument_id": j.instrument_id,
        "timeframe": j.timeframe,
        "status": j.job_status,
        "processed_candles": j.processed_candles,
        "detected_patterns_count": j.detected_patterns_count,
        "computation_duration": j.computation_duration,
        "peak_memory_mb": j.peak_memory_mb,
        "error_details": j.error_details,
    }


@router.post("/jobs/{job_id}/cancel")
def cancel_chart_pattern_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(ChartPatternDetectionJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if j.job_status == "RUNNING":
        j.job_status = "CANCELLED"
        db.commit()
    return {"id": j.id, "status": j.job_status}


@router.post("/compute", status_code=202)
def compute_chart_patterns(
    req: ChartPatternComputeRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute(
        select(ChartPatternDetectionJob).where(
            ChartPatternDetectionJob.instrument_id == req.instrument_id,
            ChartPatternDetectionJob.timeframe == req.timeframe,
            ChartPatternDetectionJob.job_status == "RUNNING",
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Chart pattern job already RUNNING (id={existing.id}).")
    background_tasks.add_task(_bg_cp_task, req)
    return {"accepted": True, "instrument_id": req.instrument_id, "timeframe": req.timeframe}


@router.get("/{pattern_id}")
def get_chart_pattern_detail(
    pattern_id: int,
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    pat = db.get(DetectedChartPattern, pattern_id)
    if pat is None:
        raise HTTPException(status_code=404, detail="Chart pattern not found.")
    if as_of_timestamp is not None and pat.available_at > as_of_timestamp:
        raise HTTPException(status_code=404, detail="Chart pattern not yet available at as_of_timestamp.")

    anchors = list(db.execute(select(ChartPatternAnchor).where(ChartPatternAnchor.chart_pattern_id == pattern_id)).scalars().all())
    boundaries = list(db.execute(select(ChartPatternBoundary).where(ChartPatternBoundary.chart_pattern_id == pattern_id)).scalars().all())
    rmap = ChartPatternRepository(db).reconstruct_as_of([pat], as_of_timestamp)
    return _serialize_cp(pat, recon=rmap[pat.id], anchors=anchors, boundaries=boundaries)


@router.get("/{pattern_id}/lifecycle")
def get_chart_pattern_lifecycle(
    pattern_id: int,
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    pat = db.get(DetectedChartPattern, pattern_id)
    if pat is None:
        raise HTTPException(status_code=404, detail="Chart pattern not found.")
    stmt = select(ChartPatternLifecycleEvent).where(ChartPatternLifecycleEvent.chart_pattern_id == pattern_id)
    if as_of_timestamp is not None:
        stmt = stmt.where(ChartPatternLifecycleEvent.available_at <= as_of_timestamp)
    evs = list(db.execute(stmt.order_by(ChartPatternLifecycleEvent.available_at.asc())).scalars().all())
    return {
        "pattern_id": pattern_id,
        "count": len(evs),
        "events": [
            {
                "event_type": e.event_type,
                "event_timestamp": e.event_timestamp.isoformat(),
                "available_at": e.available_at.isoformat(),
                "previous_status": e.previous_status,
                "new_status": e.new_status,
                "trigger_close": float(e.trigger_close) if e.trigger_close is not None else None,
                "reference_boundary": float(e.reference_boundary) if e.reference_boundary is not None else None,
                "evidence": e.event_evidence,
            }
            for e in evs
        ],
    }
