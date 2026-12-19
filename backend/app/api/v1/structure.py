from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.models.instrument import Instrument
from app.models.market_structure import (
    MarketStructureEvent,
    MarketZone,
    StructureDetectionJob,
    StructureQualityReport,
    StructureStateSnapshot,
    SwingPoint,
)
from app.repositories.phase6 import Phase6Repository
from app.services.intraday_setups.historical_replay import run_phase6_historical_replay

router = APIRouter(prefix="/structure", tags=["Market Structure"])


class StructureComputeRequest(BaseModel):
    instrument_id: int = Field(ge=1)
    timeframe: SupportedTimeframe = "5m"


def _bg_phase6_task(req: StructureComputeRequest) -> None:
    db = SessionLocal()
    try:
        run_phase6_historical_replay(db=db, instrument_id=req.instrument_id, timeframe=req.timeframe)
    except Exception:
        pass
    finally:
        db.close()


def _resolve_inst(db: Session, symbol: str) -> Instrument:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")
    return inst


@router.get("/overview")
def get_structure_overview(
    symbol: str = "NSE:NIFTY50-INDEX",
    structure_version: str = "1.0.1",
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = _resolve_inst(db, symbol)
    overview: dict[str, Any] = {}
    for tf in ("1d", "1h", "15m", "5m"):
        stmt = select(StructureStateSnapshot).where(
            StructureStateSnapshot.instrument_id == inst.id,
            StructureStateSnapshot.timeframe == tf,
            StructureStateSnapshot.structure_version == structure_version,
        )
        if as_of_timestamp is not None:
            stmt = stmt.where(StructureStateSnapshot.available_at <= as_of_timestamp)
        snap = db.execute(stmt.order_by(StructureStateSnapshot.available_at.desc()).limit(1)).scalar_one_or_none()
        overview[tf] = (
            {
                "timestamp": snap.timestamp.isoformat(),
                "available_at": snap.available_at.isoformat(),
                "structure_state": snap.structure_state,
                "last_swing_high": float(snap.last_swing_high) if snap.last_swing_high is not None else None,
                "last_swing_low": float(snap.last_swing_low) if snap.last_swing_low is not None else None,
                "premium_discount_zone": snap.premium_discount_zone,
                "range_high": float(snap.range_high) if snap.range_high is not None else None,
                "range_low": float(snap.range_low) if snap.range_low is not None else None,
                "range_midpoint": float(snap.range_midpoint) if snap.range_midpoint is not None else None,
                "structure_version": snap.structure_version,
            }
            if snap
            else None
        )
    return {"symbol": symbol, "timeframes": overview}


@router.get("/swings")
def get_swings(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "15m",
    structure_version: str = "1.0.1",
    feature_version: str = "1.0.1",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = _resolve_inst(db, symbol)
    stmt = select(SwingPoint).where(
        SwingPoint.instrument_id == inst.id,
        SwingPoint.timeframe == timeframe,
        SwingPoint.structure_version == structure_version,
        SwingPoint.feature_version == feature_version,
    )
    if as_of_timestamp is not None:
        stmt = stmt.where(SwingPoint.available_at <= as_of_timestamp)
    rows = list(db.execute(stmt.order_by(SwingPoint.pivot_timestamp.desc()).limit(limit).offset(offset)).scalars().all())
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "swing_type": r.swing_type,
                "price": float(r.price),
                "pivot_timestamp": r.pivot_timestamp.isoformat(),
                "confirmation_timestamp": r.confirmation_timestamp.isoformat(),
                "available_at": r.available_at.isoformat(),
                "structure_label": r.structure_label,
                "is_protected": r.is_protected,
                "structure_version": r.structure_version,
            }
            for r in rows
        ],
    }


@router.get("/events")
def get_structure_events(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "15m",
    event_type: str | None = None,
    direction: str | None = None,
    structure_version: str = "1.0.1",
    feature_version: str = "1.0.1",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = _resolve_inst(db, symbol)
    stmt = select(MarketStructureEvent).where(
        MarketStructureEvent.instrument_id == inst.id,
        MarketStructureEvent.timeframe == timeframe,
        MarketStructureEvent.structure_version == structure_version,
        MarketStructureEvent.feature_version == feature_version,
    )
    if event_type:
        stmt = stmt.where(MarketStructureEvent.event_type == event_type.upper())
    if direction:
        stmt = stmt.where(MarketStructureEvent.direction == direction.upper())
    if as_of_timestamp is not None:
        stmt = stmt.where(MarketStructureEvent.available_at <= as_of_timestamp)
    rows = list(db.execute(stmt.order_by(MarketStructureEvent.detected_at.desc()).limit(limit).offset(offset)).scalars().all())
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "event_type": r.event_type,
                "direction": r.direction,
                "origin_timestamp": r.origin_timestamp.isoformat(),
                "detected_at": r.detected_at.isoformat(),
                "available_at": r.available_at.isoformat(),
                "reference_level": float(r.reference_level),
                "break_price": float(r.break_price) if r.break_price is not None else None,
                "prior_structure": r.prior_structure,
                "resulting_structure": r.resulting_structure,
                "status": r.status,
                "evidence": r.evidence_json,
            }
            for r in rows
        ],
    }


@router.get("/zones")
def get_market_zones(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "15m",
    zone_type: str | None = None,
    status: str | None = None,
    structure_version: str = "1.0.1",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = _resolve_inst(db, symbol)
    stmt = select(MarketZone).where(
        MarketZone.instrument_id == inst.id,
        MarketZone.timeframe == timeframe,
        MarketZone.structure_version == structure_version,
    )
    if zone_type:
        stmt = stmt.where(MarketZone.zone_type == zone_type.upper())
    if as_of_timestamp is not None:
        stmt = stmt.where(MarketZone.available_at <= as_of_timestamp)
        all_rows = list(db.execute(stmt.order_by(MarketZone.detected_at.desc())).scalars().all())
        state_map = Phase6Repository(db).reconstruct_zone_as_of(all_rows, as_of_timestamp)
        if status:
            target = status.upper()
            all_rows = [r for r in all_rows if state_map[r.id][0] == target]
        rows = all_rows[offset : offset + limit]
    else:
        if status:
            stmt = stmt.where(MarketZone.status == status.upper())
        rows = list(db.execute(stmt.order_by(MarketZone.detected_at.desc()).limit(limit).offset(offset)).scalars().all())
        state_map = {r.id: (r.status, float(r.fill_percentage), int(r.touch_count)) for r in rows}

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "zone_type": r.zone_type,
                "direction": r.direction,
                "zone_high": float(r.zone_high),
                "zone_low": float(r.zone_low),
                "invalidation_level": float(r.invalidation_level),
                "detected_at": r.detected_at.isoformat(),
                "available_at": r.available_at.isoformat(),
                "status": state_map[r.id][0],
                "fill_percentage": state_map[r.id][1],
                "touch_count": state_map[r.id][2],
                "evidence": r.evidence_json,
            }
            for r in rows
        ],
    }


@router.get("/liquidity")
def get_liquidity_sweeps(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "15m",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_structure_events(
        symbol=symbol,
        timeframe=timeframe,
        event_type="LIQUIDITY_SWEEP",
        as_of_timestamp=as_of_timestamp,
        limit=limit,
        offset=offset,
        db=db,
    )


@router.get("/history")
def get_structure_history(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "15m",
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_structure_events(
        symbol=symbol,
        timeframe=timeframe,
        as_of_timestamp=as_of_timestamp,
        limit=limit,
        offset=offset,
        db=db,
    )


@router.get("/quality")
def get_structure_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(StructureQualityReport).order_by(StructureQualityReport.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "total_processed_candles": r.total_processed_candles,
                "duplicate_swings": r.duplicate_swings,
                "duplicate_setups": r.duplicate_setups,
                "timestamp_violations": r.timestamp_violations,
                "prefix_parity_passed": r.prefix_parity_passed,
                "quality_audit_status": r.quality_audit_status,
            }
            for r in rows
        ],
    }


@router.get("/jobs")
def get_structure_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(StructureDetectionJob).order_by(StructureDetectionJob.id.desc()).limit(20)).scalars().all())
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
                "swings_count": r.swings_count,
                "events_count": r.events_count,
                "zones_count": r.zones_count,
                "computation_duration": r.computation_duration,
                "peak_memory_mb": r.peak_memory_mb,
            }
            for r in rows
        ],
    }


@router.post("/compute", status_code=202)
def compute_structure(
    req: StructureComputeRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute(
        select(StructureDetectionJob).where(
            StructureDetectionJob.instrument_id == req.instrument_id,
            StructureDetectionJob.timeframe == req.timeframe,
            StructureDetectionJob.job_status == "RUNNING",
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Structure job already RUNNING (id={existing.id}).")
    background_tasks.add_task(_bg_phase6_task, req)
    return {"accepted": True, "instrument_id": req.instrument_id, "timeframe": req.timeframe}
