from __future__ import annotations

import hmac
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.live_data import LiveFeedHealth
from app.models.ml import MLResearchDecisionLog
from app.models.paper_trading import (
    PaperAccount,
    PaperDailySummary,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PaperPositionEvent,
    PaperReconciliationReport,
    PaperSession,
    PaperTrade,
)
from app.models.risk import RiskTradeEvaluation
from app.services.paper_trading.portfolio import (
    _d,
    _lock_paper_account,
    _update_equity_and_drawdown,
    assert_account_invariants,
    check_paper_authorization,
    check_risk_account_consistency,
    reconstruct_portfolio_state,
    sync_risk_capital_account,
)
from app.services.scheduler import verify_frozen_artifact_checksums

IST = ZoneInfo("Asia/Kolkata")

PAPER_SESSION_STATES: tuple[str, ...] = (
    "NOT_AUTHORIZED",
    "AUTHORIZED",
    "PRE_MARKET_READY",
    "OBSERVATION",
    "ACTIVE",
    "ENTRY_CLOSED",
    "SQUARE_OFF",
    "RECONCILING",
    "COMPLETED",
    "DEGRADED",
    "FAILED",
    "UNRESOLVED_EXPOSURE",
)

ALLOWED_SESSION_TRANSITIONS: dict[str, set[str]] = {
    "NOT_AUTHORIZED": {"AUTHORIZED", "FAILED"},
    "AUTHORIZED": {"PRE_MARKET_READY", "OBSERVATION", "ACTIVE", "DEGRADED", "FAILED", "ENTRY_CLOSED"},
    "PRE_MARKET_READY": {"OBSERVATION", "ACTIVE", "DEGRADED", "FAILED", "ENTRY_CLOSED"},
    "OBSERVATION": {"ACTIVE", "ENTRY_CLOSED", "SQUARE_OFF", "DEGRADED", "FAILED"},
    "ACTIVE": {"ENTRY_CLOSED", "SQUARE_OFF", "DEGRADED", "FAILED"},
    "ENTRY_CLOSED": {"SQUARE_OFF", "RECONCILING", "COMPLETED", "UNRESOLVED_EXPOSURE", "DEGRADED", "FAILED"},
    "SQUARE_OFF": {"RECONCILING", "COMPLETED", "UNRESOLVED_EXPOSURE", "DEGRADED", "FAILED"},
    "RECONCILING": {"COMPLETED", "UNRESOLVED_EXPOSURE", "FAILED"},
    "DEGRADED": {"ACTIVE", "ENTRY_CLOSED", "SQUARE_OFF", "RECONCILING", "FAILED", "UNRESOLVED_EXPOSURE"},
    "UNRESOLVED_EXPOSURE": {"RECONCILING", "COMPLETED", "FAILED"},
    "COMPLETED": set(),
    "FAILED": set(),
}


def _authenticate_operator(operator_id: str, operator_api_key: str, s: Settings) -> bool:
    return bool(
        operator_id
        and operator_id.strip()
        and operator_api_key
        and len(s.RISK_OPERATOR_API_KEY) >= 8
        and hmac.compare_digest(operator_api_key, s.RISK_OPERATOR_API_KEY)
    )


def authorize_paper_session(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date | None = None,
    operator_id: str,
    operator_api_key: str,
    expires_at_utc: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    settings: Settings | None = None,
) -> PaperSession:
    """Create or renew a date-bounded, expiry-bounded paper session authorization."""
    s = settings or get_settings()
    ok, err = check_paper_authorization(s)
    if not ok:
        raise PermissionError(err or "PAPER_TRADING_DISABLED")
    if not _authenticate_operator(operator_id, operator_api_key, s):
        raise PermissionError("OPERATOR_AUTHENTICATION_FAILED")

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess_date = session_date_ist or now.astimezone(IST).date()

    # Bound expiry strictly within the same IST trading day (<= 15:35 IST)
    session_end_ist = datetime.combine(sess_date, time(15, 35), tzinfo=IST).astimezone(timezone.utc)
    exp = expires_at_utc or session_end_ist
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    bounded_exp = min(exp, session_end_ist)

    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
    ).scalar_one_or_none()
    if sess is None:
        sess = PaperSession(
            session_uid=f"psess_{uuid.uuid4().hex[:16]}",
            account_uid=account_uid,
            session_date_ist=sess_date,
            status="AUTHORIZED",
            authorized_by=operator_id.strip(),
            authorized_at=now,
            expires_at=bounded_exp,
            revoked=False,
            paper_only=True,
            execution_authorized=False,
            created_at=now,
            updated_at=now,
        )
        db.add(sess)
    else:
        sess.status = "AUTHORIZED"
        sess.authorized_by = operator_id.strip()
        sess.authorized_at = now
        sess.expires_at = bounded_exp
        sess.revoked = False
        sess.revoked_at = None
        sess.revoked_by = None
        sess.revoked_reason = None
        sess.updated_at = now
    db.commit()
    db.refresh(sess)
    return sess


def revoke_paper_session(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date,
    operator_id: str,
    operator_api_key: str,
    reason: str,
    as_of_timestamp: datetime | None = None,
    settings: Settings | None = None,
) -> PaperSession:
    """Immediately revoke paper session authorization (blocks new entries, allows safe exits)."""
    s = settings or get_settings()
    if not _authenticate_operator(operator_id, operator_api_key, s):
        raise PermissionError("OPERATOR_AUTHENTICATION_FAILED")
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == session_date_ist)
    ).scalar_one_or_none()
    if sess is None:
        raise ValueError(f"PaperSession not found for {account_uid} on {session_date_ist}")
    sess.revoked = True
    sess.revoked_at = now
    sess.revoked_by = operator_id.strip()
    sess.revoked_reason = reason
    if sess.status in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION", "ACTIVE"):
        sess.status = "ENTRY_CLOSED"
    sess.updated_at = now
    db.commit()
    db.refresh(sess)
    return sess


def transition_paper_session(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date,
    new_status: str,
    as_of_timestamp: datetime | None = None,
) -> PaperSession:
    """Transition a PaperSession along ALLOWED_SESSION_TRANSITIONS."""
    if new_status not in PAPER_SESSION_STATES:
        raise ValueError(f"Unknown session state: {new_status}")
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == session_date_ist)
    ).scalar_one_or_none()
    if sess is None:
        raise ValueError(f"PaperSession not found for {account_uid} on {session_date_ist}")
    if sess.status != new_status:
        allowed = ALLOWED_SESSION_TRANSITIONS.get(sess.status, set())
        if new_status not in allowed:
            raise ValueError(f"Invalid PaperSession transition: {sess.status} -> {new_status}")
        sess.status = new_status
        sess.updated_at = now
        db.commit()
        db.refresh(sess)
    return sess


def recover_paper_account_state(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    as_of_timestamp: datetime | None = None,
) -> dict[str, Any]:
    """
    Crash & restart recovery:
      1. Release stale RESERVED orders that have no committed PaperFill (crash before fill).
      2. Preserve all committed fills, open positions, and pending exits.
      3. Never silently overwrite unexplained ledger mismatches.
    """
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    acc = _lock_paper_account(db, account_uid)
    stale_reserved = list(
        db.execute(
            select(PaperOrder).where(PaperOrder.account_id == acc.id, PaperOrder.status == "RESERVED")
        ).scalars().all()
    )
    released_orders: list[str] = []
    for ord_row in stale_reserved:
        has_fill = db.execute(select(PaperFill.id).where(PaperFill.order_id == ord_row.id).limit(1)).scalar_one_or_none()
        if has_fill is None:
            amt = _d(ord_row.reserved_amount_inr)
            if _d(acc.reserved_capital) >= amt:
                acc.reserved_capital = _d(acc.reserved_capital) - amt
                acc.available_cash = _d(acc.available_cash) + amt
            ord_row.status = "CANCELLED"
            ord_row.rejection_reason = "CRASH_RECOVERY_STALE_RESERVATION_RELEASED"
            ord_row.updated_at = now
            released_orders.append(ord_row.order_uid)

    if released_orders:
        acc.updated_at = now
        _update_equity_and_drawdown(acc)
        sync_risk_capital_account(db, acc, as_of_utc=now)
        db.commit()

    open_positions = list(
        db.execute(
            select(PaperPosition).where(
                PaperPosition.account_id == acc.id,
                PaperPosition.status.in_(("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT")),
            )
        ).scalars().all()
    )
    return {
        "recovered": True,
        "account_uid": account_uid,
        "released_stale_reservations": released_orders,
        "active_positions_count": len(open_positions),
        "pending_exits_count": sum(1 for p in open_positions if p.status == "PENDING_EXIT"),
        "unresolved_exits_count": sum(1 for p in open_positions if p.status == "UNRESOLVED_EXIT"),
    }


def reconcile_daily_ledger(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date | None = None,
    as_of_timestamp: datetime | None = None,
) -> dict[str, Any]:
    """
    Independently reconstruct all PaperAccount balances from durable execution
    records and compare against PaperAccount + RiskCapitalAccount.
    Persists a durable PaperReconciliationReport; never overwrites mismatched values.
    """
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess_date = session_date_ist or now.astimezone(IST).date()

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        raise ValueError(f"PaperAccount not found: {account_uid}")

    mismatches: dict[str, Any] = {}
    try:
        recon = reconstruct_portfolio_state(db, account_uid=account_uid)
    except Exception as exc:
        recon = {"reconstructed_matches_ledger": False, "error": str(exc), "drift": {}}
        mismatches["invariant_error"] = str(exc)

    if not recon.get("reconstructed_matches_ledger"):
        mismatches["ledger_drift"] = recon.get("drift", {})

    risk_chk = check_risk_account_consistency(db, account_uid=account_uid)
    if not risk_chk.get("consistent"):
        mismatches["risk_account_mismatch"] = risk_chk

    status = "PASSED" if not mismatches else "FAILED"
    report = PaperReconciliationReport(
        report_uid=f"precon_{uuid.uuid4().hex[:16]}",
        account_uid=account_uid,
        session_date_ist=sess_date,
        status=status,
        mismatches_json=mismatches,
        reconstructed_json=recon,
        resolved=(status == "PASSED"),
        created_at=now,
    )
    db.add(report)

    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
    ).scalar_one_or_none()
    if sess is not None:
        sess.reconciliation_status = status
        sess.updated_at = now

    db.commit()
    db.refresh(report)
    return {
        "report_uid": report.report_uid,
        "status": status,
        "entry_blocked": status == "FAILED",
        "mismatches": mismatches,
        "reconstructed": recon,
    }


def resolve_reconciliation_report(
    db: Session,
    *,
    report_uid: str,
    operator_id: str,
    operator_api_key: str,
    as_of_timestamp: datetime | None = None,
    settings: Settings | None = None,
) -> PaperReconciliationReport:
    """Explicitly mark a failed reconciliation report resolved by an authenticated operator."""
    s = settings or get_settings()
    if not _authenticate_operator(operator_id, operator_api_key, s):
        raise PermissionError("OPERATOR_AUTHENTICATION_FAILED")
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    rep = db.execute(select(PaperReconciliationReport).where(PaperReconciliationReport.report_uid == report_uid)).scalar_one_or_none()
    if rep is None:
        raise ValueError(f"PaperReconciliationReport not found: {report_uid}")
    rep.resolved = True
    rep.resolved_by = operator_id.strip()
    rep.resolved_at = now
    db.commit()
    db.refresh(rep)
    return rep


def generate_paper_daily_summary(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    session_date_ist: date | None = None,
    as_of_timestamp: datetime | None = None,
) -> dict[str, Any]:
    """
    Idempotently generate/update PaperDailySummary for (account, session_date_ist).
    Zero-trade days are valid (win_rate=None). Unresolved positions are never counted as completed trades.
    """
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sess_date = session_date_ist or now.astimezone(IST).date()
    sess_start_utc = datetime.combine(sess_date, time(0, 0), tzinfo=IST).astimezone(timezone.utc)
    sess_end_utc = datetime.combine(sess_date, time(23, 59, 59), tzinfo=IST).astimezone(timezone.utc)

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        raise ValueError(f"PaperAccount not found: {account_uid}")

    trades = list(
        db.execute(
            select(PaperTrade).where(PaperTrade.account_id == acc.id, PaperTrade.session_date_ist == sess_date)
        ).scalars().all()
    )
    fills_today = list(
        db.execute(
            select(PaperFill).where(
                PaperFill.account_id == acc.id,
                PaperFill.side == "BUY",
                PaperFill.fill_timestamp >= sess_start_utc,
                PaperFill.fill_timestamp <= sess_end_utc,
            )
        ).scalars().all()
    )
    unresolved = list(
        db.execute(
            select(PaperPosition).where(
                PaperPosition.account_id == acc.id,
                PaperPosition.status.in_(("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT")),
            )
        ).scalars().all()
    )

    ml_logs = list(
        db.execute(
            select(MLResearchDecisionLog).where(
                MLResearchDecisionLog.mode == "LIVE_SHADOW",
                MLResearchDecisionLog.as_of_timestamp >= sess_start_utc,
                MLResearchDecisionLog.as_of_timestamp <= sess_end_utc,
            )
        ).scalars().all()
    )
    risk_evals = list(
        db.execute(
            select(RiskTradeEvaluation).where(
                RiskTradeEvaluation.account_uid == acc.risk_account_uid,
                RiskTradeEvaluation.as_of_timestamp >= sess_start_utc,
                RiskTradeEvaluation.as_of_timestamp <= sess_end_utc,
            )
        ).scalars().all()
    )

    wins = sum(1 for t in trades if _d(t.net_pnl_inr) > Decimal("0.0000"))
    losses = sum(1 for t in trades if _d(t.net_pnl_inr) < Decimal("0.0000"))
    win_rate = round(wins / len(trades), 4) if trades else None

    gross_realized = sum((_d(t.gross_pnl_inr) for t in trades), Decimal("0.0000"))
    net_realized = sum((_d(t.net_pnl_inr) for t in trades), Decimal("0.0000"))
    total_charges = sum((_d(t.total_charges_inr) for t in trades), Decimal("0.0000"))

    exit_dist: dict[str, int] = {}
    for t in trades:
        exit_dist[t.exit_reason] = exit_dist.get(t.exit_reason, 0) + 1

    ml_rejected = sum(1 for m in ml_logs if m.decision == "REJECTED")
    missing_feat_rej = sum(
        1 for m in ml_logs if any("MISSING" in str(r) or "NON_FINITE" in str(r) for r in (m.rejection_reasons_json or []))
    )
    risk_rejected = sum(1 for r in risk_evals if r.risk_decision != "RISK_APPROVED")

    recon_res = reconcile_daily_ledger(db, account_uid=account_uid, session_date_ist=sess_date, as_of_timestamp=now)
    checksums = verify_frozen_artifact_checksums()

    existing = db.execute(
        select(PaperDailySummary).where(
            PaperDailySummary.account_id == acc.id,
            PaperDailySummary.session_date_ist == sess_date,
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = PaperDailySummary(
            account_id=acc.id,
            session_date_ist=sess_date,
            opening_equity_inr=_d(acc.initial_capital),
            closing_equity_inr=_d(acc.total_equity),
            realized_pnl_inr=net_realized,
            unrealized_pnl_inr=_d(acc.unrealized_pnl),
            total_charges_inr=total_charges,
            trades_count=len(trades),
            winning_trades=wins,
            losing_trades=losses,
            max_drawdown_pct=acc.current_drawdown_pct,
            created_at=now,
            updated_at=now,
        )
        db.add(existing)
    else:
        existing.closing_equity_inr = _d(acc.total_equity)
        existing.realized_pnl_inr = net_realized
        existing.unrealized_pnl_inr = _d(acc.unrealized_pnl)
        existing.total_charges_inr = total_charges
        existing.trades_count = len(trades)
        existing.winning_trades = wins
        existing.losing_trades = losses
        existing.max_drawdown_pct = acc.current_drawdown_pct
        existing.updated_at = now

    db.commit()
    db.refresh(existing)

    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == sess_date)
    ).scalar_one_or_none()

    return {
        "session_date_ist": sess_date.isoformat(),
        "session_status": sess.status if sess else ("UNRESOLVED_EXPOSURE" if unresolved else "COMPLETED"),
        "opening_capital_inr": str(existing.opening_equity_inr),
        "closing_equity_inr": str(existing.closing_equity_inr),
        "total_eligible_signals": sum(1 for m in ml_logs if m.decision in ("BUY_CE", "BUY_PE")),
        "ml_rejected_signals": ml_rejected,
        "missing_feature_rejections": missing_feat_rej,
        "risk_rejected_signals": risk_rejected,
        "executed_paper_entries": len(fills_today),
        "completed_trades": len(trades),
        "winning_trades": wins,
        "losing_trades": losses,
        "win_rate": win_rate,
        "gross_realized_pnl_inr": str(gross_realized),
        "net_realized_pnl_inr": str(net_realized),
        "unrealized_pnl_inr": str(_d(acc.unrealized_pnl)),
        "total_charges_inr": str(total_charges),
        "max_intraday_drawdown_pct": str(existing.max_drawdown_pct),
        "exit_reason_distribution": exit_dist,
        "unresolved_positions_count": len(unresolved),
        "unresolved_positions": [
            {
                "position_uid": p.position_uid,
                "contract_symbol": p.contract_symbol,
                "status": p.status,
                "open_qty": p.open_qty,
                "last_mark_price": str(p.last_mark_price) if p.last_mark_price is not None else None,
                "updated_at": p.updated_at.isoformat(),
            }
            for p in unresolved
        ],
        "reconciliation_status": recon_res["status"],
        "frozen_model_uid": "full_99_baseline_control_binary_lr_906a5473",
        "frozen_checksums_matched": checksums["all_matched"],
    }
