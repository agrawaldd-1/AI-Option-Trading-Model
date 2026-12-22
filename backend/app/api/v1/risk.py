import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.models.risk import (
    RiskExposureSnapshot,
    RiskKillSwitchEvent,
    RiskKillSwitchState,
    RiskReplayJob,
    RiskTradeEvaluation,
    RiskTradeProposal,
)
from app.services.risk.capital_manager import (
    compute_account_risk_budget,
    ensure_risk_config_and_account,
    get_risk_account,
)
from app.services.risk.configuration import load_risk_config
from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.historical_replay import run_historical_risk_replay
from app.services.risk.kill_switch import (
    reset_kill_switch,
    trigger_kill_switch_halt,
)
from app.services.risk.quality import compute_risk_statistics
from app.services.risk.schemas import RiskEvaluationRequest

router = APIRouter(prefix="/risk", tags=["Risk Management & Capital Protection"])

SAFETY_FLAGS = {
    "research_only": True,
    "execution_authorized": False,
    "production_approved": False,
    "live_trading_enabled": False,
}


def require_risk_auth(x_risk_auth_token: str | None = Header(default=None)) -> str:
    """
    Authenticate risk operator using dedicated RISK_OPERATOR_API_KEY (never SECRET_KEY).
    Returns server-verified operator identity.
    """
    settings = get_settings()
    if hmac.compare_digest(settings.RISK_OPERATOR_API_KEY, settings.SECRET_KEY):
        raise HTTPException(status_code=500, detail="RISK_OPERATOR_API_KEY must be distinct from SECRET_KEY.")
    if not x_risk_auth_token or not hmac.compare_digest(x_risk_auth_token, settings.RISK_OPERATOR_API_KEY):
        raise HTTPException(status_code=401, detail="Valid X-Risk-Auth-Token header required for risk operations.")
    return settings.RISK_OPERATOR_ID


class KillSwitchHaltRequest(BaseModel):
    account_uid: str = "SIM_RESEARCH_DEFAULT"
    state: str = "MANUAL_HALT"
    reason: str


class KillSwitchResetRequest(BaseModel):
    account_uid: str = "SIM_RESEARCH_DEFAULT"
    reason: str


class RiskReplayRequest(BaseModel):
    batch_size: int = 500
    max_rows: int | None = None
    account_uid: str = "SIM_HISTORICAL_REPLAY"


@router.get("/status")
def get_risk_status(account_uid: str = "SIM_RESEARCH_DEFAULT", db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg, cfg_hash = load_risk_config()
    acct = get_risk_account(db, account_uid)
    ks = (
        db.execute(select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == account_uid)).scalar_one_or_none()
        if acct is not None
        else None
    )
    stats = compute_risk_statistics(db)
    return {
        "config_version": cfg.version,
        "config_hash": cfg_hash,
        "account_uid": account_uid,
        "account_initialized": acct is not None,
        "kill_switch_state": ks.state if ks else "NOT_INITIALIZED",
        "frozen_ml_pin": cfg.frozen_ml_pin.model_dump(),
        "statistics": stats,
        **SAFETY_FLAGS,
    }


@router.get("/configuration")
def get_risk_configuration() -> dict[str, Any]:
    cfg, cfg_hash = load_risk_config()
    return {"config_hash": cfg_hash, "config": cfg.model_dump(), **SAFETY_FLAGS}


@router.get("/capital")
def get_risk_capital(account_uid: str = "SIM_RESEARCH_DEFAULT", db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg, _ = load_risk_config()
    acct = get_risk_account(db, account_uid)
    if acct is None:
        return {
            "account_uid": account_uid,
            "account_initialized": False,
            "label": cfg.capital.label,
            "budget": None,
            **SAFETY_FLAGS,
        }
    budget = compute_account_risk_budget(acct, cfg)
    return {
        "account_uid": acct.account_uid,
        "account_initialized": True,
        "label": cfg.capital.label,
        "initial_capital": acct.initial_capital,
        "realized_pnl": acct.realized_pnl,
        "unrealized_pnl": acct.unrealized_pnl,
        "max_equity": acct.max_equity,
        "current_drawdown_pct": acct.current_drawdown_pct,
        "budget": budget,
        **SAFETY_FLAGS,
    }


@router.get("/exposure")
def get_risk_exposure(account_uid: str = "SIM_RESEARCH_DEFAULT", db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg, _ = load_risk_config()
    acct = get_risk_account(db, account_uid)
    if acct is None:
        return {
            "account_uid": account_uid,
            "account_initialized": False,
            "open_positions_count": 0,
            "max_open_positions": cfg.capital.max_open_positions,
            "used_capital": 0.0,
            "recent_snapshots": [],
            **SAFETY_FLAGS,
        }
    snaps = list(
        db.execute(
            select(RiskExposureSnapshot)
            .where(RiskExposureSnapshot.account_uid == account_uid)
            .order_by(RiskExposureSnapshot.id.desc())
            .limit(20)
        )
        .scalars()
        .all()
    )
    return {
        "account_uid": acct.account_uid,
        "account_initialized": True,
        "open_positions_count": acct.open_positions_count,
        "max_open_positions": cfg.capital.max_open_positions,
        "used_capital": acct.used_capital,
        "max_capital_exposure_pct": cfg.capital.max_capital_exposure_pct,
        "max_premium_exposure_pct": cfg.capital.max_premium_exposure_pct,
        "recent_snapshots": [
            {
                "as_of_timestamp": s.as_of_timestamp.isoformat(),
                "total_capital_exposure_inr": s.total_capital_exposure_inr,
                "total_premium_exposure_inr": s.total_premium_exposure_inr,
                "exposure_pct": s.exposure_pct,
                "open_positions_count": s.open_positions_count,
            }
            for s in snaps
        ],
        **SAFETY_FLAGS,
    }


@router.get("/limits")
def get_risk_limits(account_uid: str = "SIM_RESEARCH_DEFAULT", db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg, _ = load_risk_config()
    acct = get_risk_account(db, account_uid)
    if acct is None:
        return {
            "account_uid": account_uid,
            "account_initialized": False,
            "max_trades_per_session": cfg.capital.max_trades_per_session,
            "max_consecutive_losses": cfg.cooldown.max_consecutive_losses,
            "max_portfolio_drawdown_pct": cfg.capital.max_portfolio_drawdown_pct,
            **SAFETY_FLAGS,
        }
    equity = max(float(acct.total_equity), 1e-9)
    max_daily_loss_inr = equity * cfg.capital.max_daily_loss_pct
    return {
        "account_uid": acct.account_uid,
        "account_initialized": True,
        "daily_realized_pnl": acct.daily_realized_pnl,
        "max_daily_loss_inr": round(max_daily_loss_inr, 2),
        "daily_loss_utilization_pct": round(abs(min(acct.daily_realized_pnl, 0.0)) / max(max_daily_loss_inr, 1e-9), 4),
        "weekly_realized_pnl": acct.weekly_realized_pnl,
        "daily_trades_count": acct.daily_trades_count,
        "max_trades_per_session": cfg.capital.max_trades_per_session,
        "consecutive_losses": acct.consecutive_losses,
        "max_consecutive_losses": cfg.cooldown.max_consecutive_losses,
        "cooldown_until": acct.cooldown_until.isoformat() if acct.cooldown_until else None,
        "current_drawdown_pct": acct.current_drawdown_pct,
        "max_portfolio_drawdown_pct": cfg.capital.max_portfolio_drawdown_pct,
        **SAFETY_FLAGS,
    }


@router.get("/evaluations")
def list_risk_evaluations(limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(RiskTradeEvaluation).order_by(RiskTradeEvaluation.id.desc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "evaluation_uid": r.evaluation_uid,
                "mode": r.mode,
                "config_version": r.config_version,
                "account_uid": r.account_uid,
                "decision_timestamp": r.decision_timestamp.isoformat(),
                "strategy_name": r.strategy_name,
                "strategy_direction": r.strategy_direction,
                "contract_symbol": r.contract_symbol,
                "permissible_lots": r.permissible_lots,
                "net_risk_reward": r.net_risk_reward,
                "risk_decision": r.risk_decision,
                "rejection_reasons": r.rejection_reasons_json,
                "execution_authorized": False,
            }
            for r in rows
        ],
        **SAFETY_FLAGS,
    }


@router.get("/proposals")
def list_risk_proposals(limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(RiskTradeProposal).order_by(RiskTradeProposal.id.desc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "proposal_uid": r.proposal_uid,
                "mode": r.mode,
                "config_version": r.config_version,
                "account_uid": r.account_uid,
                "decision_timestamp": r.decision_timestamp.isoformat(),
                "contract_symbol": r.contract_symbol,
                "option_type": r.option_type,
                "strike_price": r.strike_price,
                "expiry_date": r.expiry_date.isoformat(),
                "lots": r.lots,
                "quantity": r.quantity,
                "entry_price": r.entry_price,
                "stop_loss_price": r.stop_loss_price,
                "target_price": r.target_price,
                "estimated_charges_inr": r.estimated_charges_inr,
                "estimated_slippage_inr": r.estimated_slippage_inr,
                "required_capital_inr": r.required_capital_inr,
                "net_risk_inr": r.net_risk_inr,
                "net_reward_inr": r.net_reward_inr,
                "net_risk_reward": r.net_risk_reward,
                "max_premium_at_risk_inr": r.max_premium_at_risk_inr,
                "status": r.status,
                "execution_authorized": False,
            }
            for r in rows
        ],
        **SAFETY_FLAGS,
    }


@router.get("/statistics")
def get_risk_statistics_endpoint(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**compute_risk_statistics(db), **SAFETY_FLAGS}


@router.get("/kill-switch")
def get_kill_switch_endpoint(account_uid: str = "SIM_RESEARCH_DEFAULT", db: Session = Depends(get_db)) -> dict[str, Any]:
    ks = db.execute(select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == account_uid)).scalar_one_or_none()
    if ks is None:
        return {
            "account_uid": account_uid,
            "account_initialized": False,
            "state": "NOT_INITIALIZED",
            "events": [],
            **SAFETY_FLAGS,
        }
    events = list(
        db.execute(
            select(RiskKillSwitchEvent)
            .where(RiskKillSwitchEvent.account_uid == account_uid)
            .order_by(RiskKillSwitchEvent.id.desc())
            .limit(20)
        )
        .scalars()
        .all()
    )
    return {
        "account_uid": ks.account_uid,
        "account_initialized": True,
        "state": ks.state,
        "reason": ks.reason,
        "updated_by": ks.updated_by,
        "updated_at": ks.updated_at.isoformat(),
        "events": [
            {
                "previous_state": e.previous_state,
                "new_state": e.new_state,
                "action": e.action,
                "reason": e.reason,
                "authorized_by": e.authorized_by,
                "created_at": e.created_at.isoformat(),
            }
            for e in events
        ],
        **SAFETY_FLAGS,
    }


@router.post("/evaluate")
def evaluate_risk_endpoint(
    req: RiskEvaluationRequest,
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if req.mode == "HISTORICAL_REPLAY":
        raise HTTPException(
            status_code=400,
            detail="HISTORICAL_REPLAY cannot be submitted via /evaluate; use /api/v1/risk/replay.",
        )
    return evaluate_risk_decision(db, req, persist=(req.mode != "SYNTHETIC_DIAGNOSTIC"))


@router.post("/replay")
def replay_risk_endpoint(
    req: RiskReplayRequest,
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {
        **run_historical_risk_replay(db, batch_size=req.batch_size, max_rows=req.max_rows, account_uid=req.account_uid),
        **SAFETY_FLAGS,
    }


@router.post("/kill-switch/halt")
def halt_kill_switch_endpoint(
    req: KillSwitchHaltRequest,
    operator_id: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cfg, cfg_hash = load_risk_config()
    ensure_risk_config_and_account(db, cfg, cfg_hash, account_uid=req.account_uid)
    ks = trigger_kill_switch_halt(
        db,
        account_uid=req.account_uid,
        new_state=req.state,
        reason=req.reason,
        authorized_by=operator_id,
    )
    return {"account_uid": ks.account_uid, "state": ks.state, "reason": ks.reason, "updated_by": ks.updated_by, **SAFETY_FLAGS}


@router.post("/kill-switch/reset")
def reset_kill_switch_endpoint(
    req: KillSwitchResetRequest,
    operator_id: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cfg, cfg_hash = load_risk_config()
    ensure_risk_config_and_account(db, cfg, cfg_hash, account_uid=req.account_uid)
    ks = reset_kill_switch(
        db,
        account_uid=req.account_uid,
        reason=req.reason,
        authorized_by=operator_id,
    )
    return {"account_uid": ks.account_uid, "state": ks.state, "reason": ks.reason, "updated_by": ks.updated_by, **SAFETY_FLAGS}


@router.get("/jobs")
def list_risk_jobs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(RiskReplayJob).order_by(RiskReplayJob.id.desc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "job_uid": r.job_uid,
                "config_version": r.config_version,
                "status": r.status,
                "total_evaluated": r.total_evaluated,
                "approved_count": r.approved_count,
                "rejected_count": r.rejected_count,
                "data_quality_rejected_count": r.data_quality_rejected_count,
                "duration_sec": r.duration_sec,
                "peak_memory_mb": r.peak_memory_mb,
            }
            for r in rows
        ],
        **SAFETY_FLAGS,
    }
