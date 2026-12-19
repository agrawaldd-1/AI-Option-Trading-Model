from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.services.intraday_setups  # noqa: F401
from app.db.session import SessionLocal, get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.models.instrument import Instrument
from app.models.market_structure import StructureQualityReport
from app.models.setups import DetectedSetup, SetupDetectionJob, SetupLifecycleEvent
from app.repositories.phase6 import Phase6Repository
from app.services.intraday_setups.configuration import load_intraday_setups_config
from app.services.intraday_setups.historical_replay import run_phase6_historical_replay
from app.services.intraday_setups.registry import SETUP_REGISTRY

router = APIRouter(prefix="/setups", tags=["Intraday Setups"])


class SetupComputeRequest(BaseModel):
    instrument_id: int = Field(ge=1)
    timeframe: SupportedTimeframe = "5m"


def _bg_setup_task(req: SetupComputeRequest) -> None:
    db = SessionLocal()
    try:
        run_phase6_historical_replay(db=db, instrument_id=req.instrument_id, timeframe=req.timeframe)
    except Exception:
        pass
    finally:
        db.close()


def _serialize_setup(s: DetectedSetup, status_override: str | None = None) -> dict[str, Any]:
    eff_status = status_override or s.status
    return {
        "id": s.id,
        "instrument_id": s.instrument_id,
        "setup_name": s.setup_name,
        "setup_version": s.setup_version,
        "timeframe": s.timeframe,
        "direction": s.direction,
        "detected_at": s.detected_at.isoformat(),
        "confirmed_at": s.confirmed_at.isoformat() if (status_override is None or eff_status == "CONFIRMED") and s.confirmed_at else None,
        "invalidated_at": s.invalidated_at.isoformat() if (status_override is None or eff_status == "INVALIDATED") and s.invalidated_at else None,
        "expired_at": s.expired_at.isoformat() if (status_override is None or eff_status == "EXPIRED") and s.expired_at else None,
        "available_at": s.available_at.isoformat(),
        "status": eff_status,
        "reference_level": float(s.reference_level) if s.reference_level is not None else None,
        "confirmation_level": float(s.confirmation_level) if s.confirmation_level is not None else None,
        "invalidation_level": float(s.invalidation_level) if s.invalidation_level is not None else None,
        "higher_timeframe_context": s.higher_timeframe_context,
        "feature_version": s.feature_version,
        "configuration_hash": s.configuration_hash,
        "dataset_version": s.dataset_version,
        "confidence_probability": None,
        "data_quality": s.data_quality,
        "evidence": s.evidence_json,
        "unavailable_reasons": s.unavailable_reasons_json,
    }


@router.get("/definitions")
def get_setup_definitions() -> dict[str, Any]:
    cfg = load_intraday_setups_config()
    defs = SETUP_REGISTRY.list_definitions()
    return {
        "version": cfg.version,
        "feature_version": cfg.source_versions.features,
        "configuration_hash": cfg.config_hash,
        "count": len(defs),
        "items": [
            {
                **d,
                "enabled": cfg.setups[d["setup_name"]].enabled if d["setup_name"] in cfg.setups else True,
            }
            for d in defs
        ],
    }


@router.get("/active")
def get_active_setups(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "5m",
    setup_version: str = "1.0.1",
    feature_version: str = "1.0.1",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")

    stmt = select(DetectedSetup).where(
        DetectedSetup.instrument_id == inst.id,
        DetectedSetup.timeframe == timeframe,
        DetectedSetup.setup_version == setup_version,
        DetectedSetup.feature_version == feature_version,
    )
    if as_of_timestamp is not None:
        stmt = stmt.where(DetectedSetup.available_at <= as_of_timestamp)
        rows = list(db.execute(stmt.order_by(DetectedSetup.detected_at.desc())).scalars().all())
    else:
        stmt = stmt.where(DetectedSetup.status == "PENDING_CONFIRMATION")
        rows = list(db.execute(stmt.order_by(DetectedSetup.detected_at.desc()).limit(limit)).scalars().all())

    smap = Phase6Repository(db).reconstruct_setup_status_as_of(rows, as_of_timestamp)
    items = [_serialize_setup(r, status_override=smap[r.id]) for r in rows if smap[r.id] == "PENDING_CONFIRMATION"][:limit]
    return {"symbol": symbol, "timeframe": timeframe, "count": len(items), "items": items}


@router.get("/history")
def get_setup_history(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe | None = None,
    setup_name: str | None = None,
    direction: str | None = None,
    status: str | None = None,
    setup_version: str = "1.0.1",
    feature_version: str = "1.0.1",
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

    stmt = select(DetectedSetup).where(DetectedSetup.instrument_id == inst.id)
    if timeframe:
        stmt = stmt.where(DetectedSetup.timeframe == timeframe)
    if setup_name:
        stmt = stmt.where(DetectedSetup.setup_name == setup_name.upper())
    if direction:
        stmt = stmt.where(DetectedSetup.direction == direction.upper())
    if setup_version:
        stmt = stmt.where(DetectedSetup.setup_version == setup_version)
    if feature_version:
        stmt = stmt.where(DetectedSetup.feature_version == feature_version)
    if start_ts:
        stmt = stmt.where(DetectedSetup.detected_at >= start_ts)
    if end_ts:
        stmt = stmt.where(DetectedSetup.detected_at <= end_ts)

    if as_of_timestamp is not None:
        stmt = stmt.where(DetectedSetup.available_at <= as_of_timestamp)
        all_rows = list(db.execute(stmt.order_by(DetectedSetup.detected_at.desc())).scalars().all())
        smap = Phase6Repository(db).reconstruct_setup_status_as_of(all_rows, as_of_timestamp)
        if status:
            target = status.upper()
            all_rows = [r for r in all_rows if smap[r.id] == target]
        rows = all_rows[offset : offset + limit]
    else:
        if status:
            stmt = stmt.where(DetectedSetup.status == status.upper())
        rows = list(db.execute(stmt.order_by(DetectedSetup.detected_at.desc()).limit(limit).offset(offset)).scalars().all())
        smap = {r.id: r.status for r in rows}

    return {"symbol": symbol, "count": len(rows), "items": [_serialize_setup(r, status_override=smap[r.id]) for r in rows]}


@router.get("/statistics")
def get_setup_statistics(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe | None = None,
    setup_version: str = "1.0.1",
    feature_version: str = "1.0.1",
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")

    flt = [
        DetectedSetup.instrument_id == inst.id,
        DetectedSetup.setup_version == setup_version,
        DetectedSetup.feature_version == feature_version,
    ]
    if timeframe:
        flt.append(DetectedSetup.timeframe == timeframe)

    total = db.execute(select(func.count(DetectedSetup.id)).where(*flt)).scalar_one()
    by_status = db.execute(select(DetectedSetup.status, func.count(DetectedSetup.id)).where(*flt).group_by(DetectedSetup.status)).all()
    by_setup = db.execute(select(DetectedSetup.setup_name, func.count(DetectedSetup.id)).where(*flt).group_by(DetectedSetup.setup_name)).all()
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "total_detected": int(total),
        "by_status": {r[0]: int(r[1]) for r in by_status},
        "by_setup": {r[0]: int(r[1]) for r in by_setup},
    }


@router.get("/coverage")
def get_setup_coverage(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.execute(
        select(
            DetectedSetup.instrument_id,
            DetectedSetup.timeframe,
            DetectedSetup.setup_version,
            DetectedSetup.feature_version,
            func.count(DetectedSetup.id),
            func.min(DetectedSetup.detected_at),
            func.max(DetectedSetup.detected_at),
        ).group_by(
            DetectedSetup.instrument_id,
            DetectedSetup.timeframe,
            DetectedSetup.setup_version,
            DetectedSetup.feature_version,
        )
    ).all()
    return {
        "items": [
            {
                "instrument_id": r[0],
                "timeframe": r[1],
                "setup_version": r[2],
                "feature_version": r[3],
                "count": int(r[4]),
                "earliest": r[5].isoformat() if r[5] else None,
                "latest": r[6].isoformat() if r[6] else None,
            }
            for r in rows
        ]
    }


@router.get("/quality")
def get_setup_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(StructureQualityReport).order_by(StructureQualityReport.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "total_processed_candles": r.total_processed_candles,
                "duplicate_setups": r.duplicate_setups,
                "timestamp_violations": r.timestamp_violations,
                "prefix_parity_passed": r.prefix_parity_passed,
                "quality_audit_status": r.quality_audit_status,
            }
            for r in rows
        ],
    }


@router.get("/jobs")
def get_setup_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(SetupDetectionJob).order_by(SetupDetectionJob.id.desc()).limit(20)).scalars().all())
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
                "detected_setups_count": r.detected_setups_count,
                "computation_duration": r.computation_duration,
                "peak_memory_mb": r.peak_memory_mb,
            }
            for r in rows
        ],
    }


@router.post("/compute", status_code=202)
def compute_setups(
    req: SetupComputeRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute(
        select(SetupDetectionJob).where(
            SetupDetectionJob.instrument_id == req.instrument_id,
            SetupDetectionJob.timeframe == req.timeframe,
            SetupDetectionJob.job_status == "RUNNING",
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Setup job already RUNNING (id={existing.id}).")
    background_tasks.add_task(_bg_setup_task, req)
    return {"accepted": True, "instrument_id": req.instrument_id, "timeframe": req.timeframe}


@router.get("/{setup_id}")
def get_setup_detail(
    setup_id: int,
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    st = db.get(DetectedSetup, setup_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Setup not found.")
    if as_of_timestamp is not None and st.available_at > as_of_timestamp:
        raise HTTPException(status_code=404, detail="Setup not yet available at as_of_timestamp.")

    ev_stmt = select(SetupLifecycleEvent).where(SetupLifecycleEvent.setup_id == setup_id)
    if as_of_timestamp is not None:
        ev_stmt = ev_stmt.where(SetupLifecycleEvent.available_at <= as_of_timestamp)
    ev_rows = list(db.execute(ev_stmt.order_by(SetupLifecycleEvent.available_at.asc())).scalars().all())
    smap = Phase6Repository(db).reconstruct_setup_status_as_of([st], as_of_timestamp)
    return {
        **_serialize_setup(st, status_override=smap[st.id]),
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
