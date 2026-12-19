from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.models.phase9_intelligence import (
    VolatilityComputationJob,
    VolatilityQualityReport,
    VolatilityRegimeEvent,
    VolatilitySnapshot,
)
from app.services.volatility.historical_replay import run_volatility_historical_replay

router = APIRouter(prefix="/volatility", tags=["Volatility Engine"])


class VolatilityComputeRequest(BaseModel):
    underlying: str = "NIFTY"
    timeframe: SupportedTimeframe = "1d"


def _bg_vol_replay(req: VolatilityComputeRequest) -> None:
    db = SessionLocal()
    try:
        run_volatility_historical_replay(db=db, timeframe=req.timeframe, underlying=req.underlying)
    except Exception:
        pass
    finally:
        db.close()


def _latest_vol_snapshot(
    db: Session,
    underlying: str,
    timeframe: str,
    as_of_timestamp: datetime | None,
    configuration_version: str,
    dataset_version: str | None,
) -> VolatilitySnapshot | None:
    stmt = select(VolatilitySnapshot).where(
        VolatilitySnapshot.underlying == underlying,
        VolatilitySnapshot.timeframe == timeframe,
        VolatilitySnapshot.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(VolatilitySnapshot.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(VolatilitySnapshot.available_at <= as_of_timestamp)
    return db.execute(stmt.order_by(VolatilitySnapshot.available_at.desc()).limit(1)).scalar_one_or_none()


@router.get("/overview")
def get_volatility_overview(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _latest_vol_snapshot(db, underlying, timeframe, as_of_timestamp, configuration_version, dataset_version)
    if snap is None:
        return {"item": None, "status": "UNAVAILABLE"}
    return {
        "item": {
            "underlying": snap.underlying,
            "timeframe": snap.timeframe,
            "timestamp": snap.timestamp.isoformat(),
            "available_at": snap.available_at.isoformat(),
            "vix_value": snap.vix_value,
            "vix_pct_change": snap.vix_pct_change,
            "vix_trend": snap.vix_trend,
            "realized_volatility": snap.realized_volatility,
            "atm_iv": snap.atm_iv,
            "iv_percentile": snap.iv_percentile,
            "iv_rank": snap.iv_rank,
            "iv_rv_ratio": snap.iv_rv_ratio,
            "iv_rv_classification": snap.iv_rv_classification,
            "expected_move_points": snap.expected_move_points,
            "volatility_regime": snap.volatility_regime,
            "data_quality_status": snap.data_quality_status,
            "configuration_version": snap.configuration_version,
            "dataset_version": snap.dataset_version,
        }
    }


@router.get("/vix")
def get_volatility_vix(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _latest_vol_snapshot(db, underlying, timeframe, as_of_timestamp, configuration_version, dataset_version)
    return {"item": snap.vix_json if snap else None}


@router.get("/realized")
def get_volatility_realized(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _latest_vol_snapshot(db, underlying, timeframe, as_of_timestamp, configuration_version, dataset_version)
    return {"item": snap.rv_json if snap else None}


@router.get("/implied")
def get_volatility_implied(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _latest_vol_snapshot(db, underlying, timeframe, as_of_timestamp, configuration_version, dataset_version)
    return {"item": snap.iv_json if snap else None}


@router.get("/iv-rv")
def get_volatility_iv_rv(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _latest_vol_snapshot(db, underlying, timeframe, as_of_timestamp, configuration_version, dataset_version)
    if snap is None:
        return {"item": None}
    return {
        "item": {
            "atm_iv": snap.atm_iv,
            "realized_volatility": snap.realized_volatility,
            "iv_minus_rv": snap.iv_json.get("iv_minus_rv"),
            "iv_rv_ratio": snap.iv_rv_ratio,
            "iv_rv_classification": snap.iv_rv_classification,
            "is_lagged_eod": snap.iv_json.get("is_lagged_eod"),
        }
    }


@router.get("/regime")
def get_volatility_regime(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _latest_vol_snapshot(db, underlying, timeframe, as_of_timestamp, configuration_version, dataset_version)
    return {"item": snap.regime_json if snap else None}


@router.get("/history")
def get_volatility_history(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    start_ts: datetime | None = None,
    end_ts: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    limit: int = Query(default=120, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(VolatilitySnapshot).where(
        VolatilitySnapshot.underlying == underlying,
        VolatilitySnapshot.timeframe == timeframe,
        VolatilitySnapshot.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(VolatilitySnapshot.dataset_version == dataset_version)
    if start_ts is not None:
        stmt = stmt.where(VolatilitySnapshot.timestamp >= start_ts)
    if end_ts is not None:
        stmt = stmt.where(VolatilitySnapshot.timestamp <= end_ts)
    if as_of_timestamp is not None:
        stmt = stmt.where(VolatilitySnapshot.available_at <= as_of_timestamp)

    rows = list(db.execute(stmt.order_by(VolatilitySnapshot.timestamp.desc()).limit(limit)).scalars().all())
    rows.reverse()
    return {
        "count": len(rows),
        "items": [
            {
                "timestamp": r.timestamp.isoformat(),
                "available_at": r.available_at.isoformat(),
                "vix_value": r.vix_value,
                "realized_volatility": r.realized_volatility,
                "atm_iv": r.atm_iv,
                "iv_rv_ratio": r.iv_rv_ratio,
                "volatility_regime": r.volatility_regime,
            }
            for r in rows
        ],
    }


@router.get("/quality")
def get_volatility_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(VolatilityQualityReport).order_by(VolatilityQualityReport.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "total_snapshots": r.total_snapshots,
                "duplicate_snapshots": r.duplicate_snapshots,
                "timestamp_violations": r.timestamp_violations,
                "non_finite_values": r.non_finite_values,
                "quality_audit_status": r.quality_audit_status,
            }
            for r in rows
        ],
    }


@router.get("/jobs")
def get_volatility_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(VolatilityComputationJob).order_by(VolatilityComputationJob.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "batch_id": r.batch_id,
                "timeframe": r.timeframe,
                "status": r.job_status,
                "processed_bars": r.processed_bars,
                "snapshots_count": r.snapshots_count,
                "regime_events_count": r.regime_events_count,
                "computation_duration": r.computation_duration,
                "peak_memory_mb": r.peak_memory_mb,
            }
            for r in rows
        ],
    }


@router.post("/compute", status_code=202)
def compute_volatility(req: VolatilityComputeRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    background_tasks.add_task(_bg_vol_replay, req)
    return {"status": "ACCEPTED", "underlying": req.underlying, "timeframe": req.timeframe}


@router.post("/jobs/{job_id}/cancel")
def cancel_volatility_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(VolatilityComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Volatility job not found.")
    if j.job_status == "RUNNING":
        j.job_status = "CANCELLED"
        db.commit()
    return {"id": j.id, "status": j.job_status}
