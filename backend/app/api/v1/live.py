from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.risk import SAFETY_FLAGS, require_risk_auth
from app.core.config import get_settings
from app.db.session import get_db
from app.models.instrument import Instrument
from app.models.ml import MLResearchDecisionLog
from app.models.options_analysis import OptionQuote
from app.models.strategies import StrategyDecisionLedger
from app.services.backtesting.data_loader import check_historical_execution_data_readiness
from app.services.broker.fyers.authentication import get_auth_status
from app.services.live_data.data_quality import get_live_data_quality_summary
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
    s = get_settings()
    auth = get_auth_status(db, s)
    health = get_live_feed_health_status(db)
    holdout = get_holdout_collection_status(db)
    quality = get_live_data_quality_summary(db)
    latest_strat = db.execute(
        select(StrategyDecisionLedger)
        .where(StrategyDecisionLedger.research_profile == "ONLINE_LIVE_STRATEGY_V1")
        .order_by(StrategyDecisionLedger.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    latest_shadow = db.execute(
        select(MLResearchDecisionLog)
        .where(MLResearchDecisionLog.mode == "LIVE_SHADOW")
        .order_by(MLResearchDecisionLog.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return {
        "auth_status": auth,
        "feed_health": health,
        "holdout_collection": holdout,
        "data_quality": quality,
        "live_pipeline": {
            "live_pipeline_inference_enabled": s.LIVE_PIPELINE_INFERENCE_ENABLED,
            "latest_strategy": {
                "decision": latest_strat.decision,
                "strategy_name": latest_strat.strategy_name,
                "decision_timestamp": latest_strat.decision_timestamp.isoformat(),
                "rejection_reasons": latest_strat.rejection_reasons_json,
            }
            if latest_strat
            else None,
            "latest_shadow_ml": {
                "decision": latest_shadow.decision,
                "raw_movement_score": latest_shadow.raw_movement_score,
                "threshold_value": latest_shadow.threshold_value,
                "rejection_reasons": latest_shadow.rejection_reasons_json,
                "inference_timestamp": latest_shadow.inference_timestamp.isoformat(),
            }
            if latest_shadow
            else None,
        },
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
def live_options_chain(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)) -> dict[str, Any]:
    cnt = int(
        db.execute(
            select(func.count(OptionQuote.id)).where(
                OptionQuote.bid_price.is_not(None),
                OptionQuote.ask_price.is_not(None),
                OptionQuote.bid_price > 0,
                OptionQuote.ask_price >= OptionQuote.bid_price,
            )
        ).scalar_one()
    )
    rows = db.execute(
        select(OptionQuote, Instrument)
        .join(Instrument, Instrument.id == OptionQuote.instrument_id)
        .where(
            OptionQuote.bid_price.is_not(None),
            OptionQuote.ask_price.is_not(None),
            OptionQuote.bid_price > 0,
            OptionQuote.ask_price >= OptionQuote.bid_price,
        )
        .order_by(OptionQuote.exchange_timestamp.desc(), OptionQuote.id.desc())
        .limit(limit)
    ).all()
    return {
        "status": "AVAILABLE" if cnt > 0 else "UNAVAILABLE_DISCONNECTED",
        "intraday_quotes_count": cnt,
        "items": [
            {
                "symbol": inst.symbol,
                "option_type": inst.option_type,
                "strike_price": float(inst.strike_price) if inst.strike_price is not None else None,
                "expiry_date": inst.expiry_date.isoformat() if inst.expiry_date else None,
                "exchange_timestamp": q.exchange_timestamp.isoformat(),
                "ltp": float(q.last_traded_price) if q.last_traded_price is not None else None,
                "bid_price": float(q.bid_price),
                "ask_price": float(q.ask_price),
                "bid_quantity": q.bid_quantity,
                "ask_quantity": q.ask_quantity,
                "volume": q.volume,
                "open_interest": q.open_interest,
            }
            for q, inst in rows
        ],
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
