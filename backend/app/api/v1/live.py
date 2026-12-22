from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.risk import SAFETY_FLAGS, require_risk_auth
from app.db.session import get_db
from app.models.options_analysis import OptionQuote
from app.services.backtesting.data_loader import check_historical_execution_data_readiness
from app.services.live_data.holdout_collector import get_holdout_collection_status
from app.services.live_data.ingestion import (
    start_live_ingestion_job,
    stop_live_ingestion_jobs,
    trigger_historical_catchup_sync,
)
from app.services.live_data.monitoring import get_live_feed_health_status, list_live_ingestion_jobs

router = APIRouter(prefix="/live", tags=["Live Market Data & Recorder"])


class StartIngestionRequest(BaseModel):
    symbols: list[str] | None = None


@router.get("/status")
def live_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    health = get_live_feed_health_status(db)
    holdout = get_holdout_collection_status(db)
    return {
        "feed_health": health,
        "holdout_collection": holdout,
        "market_hours_streaming_verified": False,
        **SAFETY_FLAGS,
    }


@router.get("/feed-health")
def live_feed_health(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**get_live_feed_health_status(db), **SAFETY_FLAGS}


@router.get("/quotes")
def live_quotes(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(OptionQuote).order_by(OptionQuote.id.desc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "instrument_id": r.instrument_id,
                "exchange_timestamp": r.exchange_timestamp.isoformat(),
                "ltp": float(r.last_traded_price) if r.last_traded_price is not None else None,
                "bid_price": float(r.bid_price) if r.bid_price is not None else None,
                "ask_price": float(r.ask_price) if r.ask_price is not None else None,
                "volume": r.volume,
                "open_interest": r.open_interest,
                "data_source": r.data_source,
            }
            for r in rows
        ],
        **SAFETY_FLAGS,
    }


@router.get("/options-chain")
def live_options_chain(db: Session = Depends(get_db)) -> dict[str, Any]:
    cnt = int(db.execute(select(func.count(OptionQuote.id))).scalar_one())
    return {
        "status": "AVAILABLE" if cnt > 0 else "UNAVAILABLE_DISCONNECTED",
        "intraday_quotes_count": cnt,
        "items": [],
        **SAFETY_FLAGS,
    }


@router.get("/data-coverage")
def live_data_coverage(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**check_historical_execution_data_readiness(db), **SAFETY_FLAGS}


@router.get("/ingestion-jobs")
def live_ingestion_jobs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    items = list_live_ingestion_jobs(db, limit=limit)
    return {"count": len(items), "items": items, **SAFETY_FLAGS}


@router.post("/ingestion/start")
def live_ingestion_start(
    req: StartIngestionRequest,
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {**start_live_ingestion_job(db, symbols=req.symbols), **SAFETY_FLAGS}


@router.post("/ingestion/stop")
def live_ingestion_stop(
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {**stop_live_ingestion_jobs(db), **SAFETY_FLAGS}


@router.post("/historical-sync")
def live_historical_sync(
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {**trigger_historical_catchup_sync(db), **SAFETY_FLAGS}
