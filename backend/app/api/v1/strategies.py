from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.services.strategies.evaluators  # noqa: F401
from app.db.session import SessionLocal, get_db
from app.models.strategies import (
    StrategyComputationJob,
    StrategyDecisionLedger,
    StrategyQualityReport,
    StrategySignal,
)
from app.services.strategies.configuration import load_strategies_config
from app.services.strategies.historical_replay import run_strategy_historical_replay
from app.services.strategies.lifecycle import session_cutoff_utc_for
from app.services.strategies.registry import STRATEGY_REGISTRY

router = APIRouter(prefix="/strategies", tags=["Rule-Based Strategy Engine"])


class StrategyComputeRequest(BaseModel):
    underlying: str = "NIFTY"
    research_profile: str = "SPOT_RESEARCH_BASELINE"


def _bg_strategy_replay(req: StrategyComputeRequest) -> None:
    db = SessionLocal()
    try:
        run_strategy_historical_replay(db=db, underlying=req.underlying, research_profile=req.research_profile)
    except Exception:
        pass
    finally:
        db.close()


def _serialize_signal(s: StrategySignal, as_of_timestamp: datetime | None = None) -> dict[str, Any]:
    eff_status = s.lifecycle_status
    eff_expired_at = s.expired_at
    if as_of_timestamp is not None:
        session_cutoff = session_cutoff_utc_for(s.available_at, "15:30")
        if s.invalidated_at is not None and s.invalidated_at <= as_of_timestamp:
            eff_status = "INVALIDATED"
        elif s.expired_at is not None and s.expired_at <= as_of_timestamp:
            eff_status = "EXPIRED"
        elif as_of_timestamp >= session_cutoff:
            eff_status = "EXPIRED"
            eff_expired_at = session_cutoff
        else:
            eff_status = "ACTIVE"
    return {
        "id": s.id,
        "signal_uid": s.signal_uid,
        "strategy_name": s.strategy_name,
        "underlying": s.underlying,
        "timeframe": s.timeframe,
        "research_profile": s.research_profile,
        "decision": s.decision,
        "lifecycle_status": eff_status,
        "signal_timestamp": s.signal_timestamp.isoformat(),
        "available_at": s.available_at.isoformat(),
        "expired_at": eff_expired_at.isoformat() if (as_of_timestamp is None or eff_status == "EXPIRED") and eff_expired_at else None,
        "invalidated_at": s.invalidated_at.isoformat() if (as_of_timestamp is None or eff_status == "INVALIDATED") and s.invalidated_at else None,
        "source_episode_key": s.source_episode_key,
        "invalidation_level": s.invalidation_level,
        "source_dataset_identities": s.source_dataset_identities_json,
        "daily_trend": s.daily_trend,
        "htf_bias": s.htf_bias,
        "volatility_regime": s.volatility_regime,
        "supporting_evidence": s.supporting_evidence_json,
        "conflicting_evidence": s.conflicting_evidence_json,
        "rejection_reasons": s.rejection_reasons_json,
        "metadata": s.metadata_json,
        "strategy_version": s.strategy_version,
        "dataset_version": s.dataset_version,
        "confidence_probability": None,
        "execution_authorized": False,
    }


@router.get("/definitions")
def get_strategy_definitions() -> dict[str, Any]:
    cfg = load_strategies_config()
    defs = STRATEGY_REGISTRY.list_definitions()
    return {
        "version": cfg.version,
        "configuration_hash": cfg.config_hash,
        "research_profiles": {k: v.model_dump() for k, v in cfg.research_profiles.items()},
        "count": len(defs),
        "items": [
            {
                **d,
                "enabled": cfg.strategies[d["strategy_name"]].enabled if d["strategy_name"] in cfg.strategies else True,
            }
            for d in defs
        ],
    }


@router.get("/active")
def get_active_signals(
    underlying: str = "NIFTY",
    strategy_version: str = "1.0.2",
    research_profile: str | None = None,
    dataset_version: str | None = None,
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(StrategySignal).where(
        StrategySignal.underlying == underlying,
        StrategySignal.strategy_version == strategy_version,
    )
    if research_profile is not None:
        stmt = stmt.where(StrategySignal.research_profile == research_profile)
    if dataset_version is not None:
        stmt = stmt.where(StrategySignal.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(StrategySignal.available_at <= as_of_timestamp)
        rows = list(db.execute(stmt.order_by(StrategySignal.available_at.desc()).limit(limit * 3)).scalars().all())
        items = [_serialize_signal(r, as_of_timestamp) for r in rows]
        items = [i for i in items if i["lifecycle_status"] == "ACTIVE"][:limit]
    else:
        stmt = stmt.where(StrategySignal.lifecycle_status == "ACTIVE")
        rows = list(db.execute(stmt.order_by(StrategySignal.available_at.desc()).limit(limit)).scalars().all())
        items = [_serialize_signal(r) for r in rows]
    return {"underlying": underlying, "strategy_version": strategy_version, "count": len(items), "items": items}


@router.get("/history")
def get_signal_history(
    underlying: str = "NIFTY",
    strategy_name: str | None = None,
    decision: str | None = None,
    strategy_version: str = "1.0.2",
    research_profile: str | None = None,
    dataset_version: str | None = None,
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(StrategySignal).where(
        StrategySignal.underlying == underlying,
        StrategySignal.strategy_version == strategy_version,
    )
    if research_profile is not None:
        stmt = stmt.where(StrategySignal.research_profile == research_profile)
    if strategy_name:
        stmt = stmt.where(StrategySignal.strategy_name == strategy_name.upper())
    if decision:
        stmt = stmt.where(StrategySignal.decision == decision.upper())
    if dataset_version is not None:
        stmt = stmt.where(StrategySignal.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(StrategySignal.available_at <= as_of_timestamp)

    rows = list(db.execute(stmt.order_by(StrategySignal.available_at.desc()).limit(limit).offset(offset)).scalars().all())
    return {
        "underlying": underlying,
        "strategy_version": strategy_version,
        "count": len(rows),
        "items": [_serialize_signal(r, as_of_timestamp) for r in rows],
    }


@router.get("/summary")
def get_strategy_summary(
    underlying: str = "NIFTY",
    strategy_version: str = "1.0.2",
    research_profile: str | None = None,
    dataset_version: str | None = None,
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    flt = [
        StrategySignal.underlying == underlying,
        StrategySignal.strategy_version == strategy_version,
    ]
    l_flt = [
        StrategyDecisionLedger.underlying == underlying,
        StrategyDecisionLedger.strategy_version == strategy_version,
    ]
    if research_profile is not None:
        flt.append(StrategySignal.research_profile == research_profile)
        l_flt.append(StrategyDecisionLedger.research_profile == research_profile)
    if dataset_version is not None:
        flt.append(StrategySignal.dataset_version == dataset_version)
        l_flt.append(StrategyDecisionLedger.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        flt.append(StrategySignal.available_at <= as_of_timestamp)
        l_flt.append(StrategyDecisionLedger.available_at <= as_of_timestamp)

    total = db.execute(select(func.count(StrategySignal.id)).where(*flt)).scalar_one()
    by_strat = db.execute(select(StrategySignal.strategy_name, func.count(StrategySignal.id)).where(*flt).group_by(StrategySignal.strategy_name)).all()

    ledger_dec = db.execute(
        select(StrategyDecisionLedger.decision, func.count(StrategyDecisionLedger.id)).where(*l_flt).group_by(StrategyDecisionLedger.decision)
    ).all()
    if ledger_dec:
        by_decision = {r[0]: int(r[1]) for r in ledger_dec}
        evaluated_timestamps = sum(by_decision.values())
    else:
        sig_dec = db.execute(select(StrategySignal.decision, func.count(StrategySignal.id)).where(*flt).group_by(StrategySignal.decision)).all()
        by_decision = {r[0]: int(r[1]) for r in sig_dec}
        evaluated_timestamps = int(total)

    latest_q = db.execute(select(StrategyQualityReport).order_by(StrategyQualityReport.id.desc()).limit(1)).scalar_one_or_none()
    rej_dist = (latest_q.report_json or {}).get("rejection_reason_counts", {}) if latest_q else {}

    return {
        "underlying": underlying,
        "strategy_version": strategy_version,
        "research_profile": research_profile or "ALL",
        "total_signals": int(total),
        "evaluated_timestamps": int(evaluated_timestamps),
        "by_decision": by_decision,
        "by_strategy": {r[0]: int(r[1]) for r in by_strat},
        "rejection_reason_counts": rej_dist,
    }


@router.get("/quality")
def get_strategy_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(StrategyQualityReport).order_by(StrategyQualityReport.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "total_signals": r.total_signals,
                "duplicate_signals": r.duplicate_signals,
                "timestamp_violations": r.timestamp_violations,
                "missing_evidence_count": r.missing_evidence_count,
                "quality_audit_status": r.quality_audit_status,
                "report": r.report_json,
            }
            for r in rows
        ],
    }


@router.get("/jobs")
def get_strategy_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(StrategyComputationJob).order_by(StrategyComputationJob.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "batch_id": r.batch_id,
                "strategy_version": r.strategy_version,
                "research_profile": r.research_profile,
                "status": r.job_status,
                "processed_bars": r.processed_bars,
                "signals_generated": r.signals_generated,
                "buy_ce_count": r.buy_ce_count,
                "buy_pe_count": r.buy_pe_count,
                "no_trade_count": r.no_trade_count,
                "computation_duration": r.computation_duration,
                "peak_memory_mb": r.peak_memory_mb,
            }
            for r in rows
        ],
    }


@router.post("/compute", status_code=202)
def compute_strategies(req: StrategyComputeRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    background_tasks.add_task(_bg_strategy_replay, req)
    return {"status": "ACCEPTED", "underlying": req.underlying, "research_profile": req.research_profile}


@router.post("/jobs/{job_id}/cancel")
def cancel_strategy_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(StrategyComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Strategy job not found.")
    if j.job_status == "RUNNING":
        j.job_status = "CANCELLED"
        db.commit()
    return {"id": j.id, "status": j.job_status}
