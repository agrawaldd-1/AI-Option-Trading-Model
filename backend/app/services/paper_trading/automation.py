from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.ml import MLResearchDecisionLog
from app.models.paper_trading import PaperAccount, PaperPosition
from app.models.risk import RiskTradeProposal
from app.services.paper_trading.execution import execute_paper_entry
from app.services.paper_trading.portfolio import check_paper_session_authorization
from app.services.paper_trading.position_monitor import ACTIVE_POSITION_STATUSES


def get_active_paper_contract_symbols(db: Session, *, account_uid: str = "PAPER_DEFAULT") -> list[str]:
    """Return distinct option contract symbols for all active/pending paper positions."""
    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        return []
    rows = db.execute(
        select(PaperPosition.contract_symbol)
        .where(PaperPosition.account_id == acc.id, PaperPosition.status.in_(ACTIVE_POSITION_STATUSES))
        .distinct()
    ).scalars().all()
    return [str(r) for r in rows if r]


def merge_open_position_subscriptions(
    db: Session,
    *,
    base_symbols: list[str],
    account_uid: str = "PAPER_DEFAULT",
) -> list[str]:
    """Ensure active paper position contracts stay subscribed even when ATM strikes shift."""
    active = get_active_paper_contract_symbols(db, account_uid=account_uid)
    seen = set(base_symbols)
    merged = list(base_symbols)
    for sym in active:
        if sym not in seen:
            merged.append(sym)
            seen.add(sym)
    return merged


def process_live_shadow_to_paper_entry(
    db: Session,
    *,
    inf_res: dict[str, Any],
    account_uid: str = "PAPER_DEFAULT",
    as_of_timestamp: datetime | None = None,
    require_session_record: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Bridge an accepted LIVE_SHADOW inference result + RISK_APPROVED proposal into
    authorized paper execution. Never forces trades or bypasses any risk/ML gate.
    """
    s = settings or get_settings()
    auth_ok, auth_err = check_paper_session_authorization(s)
    if not auth_ok:
        return {"executed": False, "status": "REJECTED", "reason": auth_err}

    if inf_res.get("mode", "LIVE_SHADOW") != "LIVE_SHADOW":
        return {"executed": False, "status": "REJECTED", "reason": "NON_LIVE_SHADOW_SIGNAL"}

    decision = inf_res.get("decision")
    if decision not in ("BUY_CE", "BUY_PE"):
        return {"executed": False, "status": "SKIPPED", "reason": f"NON_ENTRY_DECISION:{decision}"}

    dec_log_id = inf_res.get("decision_log_id")
    if dec_log_id is None:
        raw_ts = inf_res.get("decision_timestamp") or inf_res.get("as_of_timestamp")
        if raw_ts is None:
            return {"executed": False, "status": "REJECTED", "reason": "MISSING_DECISION_LOG_REFERENCE"}
        ts_dt = datetime.fromisoformat(raw_ts) if isinstance(raw_ts, str) else raw_ts
        ml_log = db.execute(
            select(MLResearchDecisionLog)
            .where(MLResearchDecisionLog.mode == "LIVE_SHADOW", MLResearchDecisionLog.decision_timestamp == ts_dt)
            .order_by(MLResearchDecisionLog.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if ml_log is None:
            return {"executed": False, "status": "REJECTED", "reason": "ML_DECISION_LOG_NOT_FOUND"}
        dec_log_id = ml_log.id
    else:
        ml_log = db.execute(select(MLResearchDecisionLog).where(MLResearchDecisionLog.id == int(dec_log_id))).scalar_one_or_none()
        if ml_log is None:
            return {"executed": False, "status": "REJECTED", "reason": "ML_DECISION_LOG_NOT_FOUND"}

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        return {"executed": False, "status": "REJECTED", "reason": "PAPER_ACCOUNT_NOT_FOUND"}

    proposal = db.execute(
        select(RiskTradeProposal)
        .where(
            RiskTradeProposal.account_uid == acc.risk_account_uid,
            RiskTradeProposal.status == "RISK_APPROVED",
            RiskTradeProposal.execution_authorized.is_(False),
            RiskTradeProposal.ml_model_uid == ml_log.model_uid,
            RiskTradeProposal.ml_policy_version == ml_log.policy_version,
            RiskTradeProposal.decision_timestamp == (ml_log.decision_timestamp or ml_log.as_of_timestamp),
        )
        .order_by(RiskTradeProposal.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if proposal is None:
        return {"executed": False, "status": "REJECTED", "reason": "NO_MATCHING_RISK_APPROVED_PROPOSAL"}

    return execute_paper_entry(
        db,
        account_uid=account_uid,
        decision_log_id=ml_log.id,
        proposal_uid=proposal.proposal_uid,
        as_of_timestamp=as_of_timestamp or datetime.now(timezone.utc),
        require_session_record=require_session_record,
        settings=s,
    )
