from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal
import re
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.risk import require_risk_auth
from app.core.config import get_settings
from app.db.session import get_db
from app.market_data.services.trading_calendar import is_nse_trading_day
from app.models.instrument import Instrument
from app.models.live_data import LiveFeedHealth
from app.models.options_analysis import OptionQuote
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
from app.models.risk import RiskCapitalAccount, RiskKillSwitchState
from app.services.paper_trading import (
    ACTIVE_POSITION_STATUSES,
    authorize_paper_session,
    execute_manual_paper_exit,
    generate_paper_daily_summary,
    reconcile_daily_ledger,
    revoke_paper_session,
)
from app.services.risk.configuration import load_risk_config
from app.services.risk.kill_switch import reset_kill_switch, trigger_kill_switch_halt
from app.services.scheduler import verify_frozen_artifact_checksums

IST = ZoneInfo("Asia/Kolkata")
ACCOUNT_UID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")

router = APIRouter(prefix="/paper", tags=["Paper Trading & Operator Controls"])


def _validate_account_uid(account_uid: str) -> str:
    if not ACCOUNT_UID_RE.match(account_uid or ""):
        raise HTTPException(status_code=400, detail="INVALID_ACCOUNT_UID")
    return account_uid


def _get_account_or_404(db: Session, account_uid: str) -> PaperAccount:
    _validate_account_uid(account_uid)
    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        raise HTTPException(status_code=404, detail=f"PAPER_ACCOUNT_NOT_FOUND:{account_uid}")
    return acc


def _dec_str(val: Decimal | float | None) -> str | None:
    if val is None:
        return None
    return str(Decimal(str(val)).quantize(Decimal("0.0001")))


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class PaperStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paper_trading_enabled: bool
    paper_session_authorized_flag: bool
    live_trading_enabled: bool
    fyers_order_execution_enabled: bool
    trading_date_ist: str
    session_lifecycle_state: str
    session_authorized: bool
    session_expires_at: datetime | None
    market_data_feed_status: str
    entry_eligible: bool
    entry_blocking_reasons: list[str]
    open_position_count: int
    unresolved_exposure_count: int
    reconciliation_status: str | None
    frozen_model_uid: str
    frozen_policy_version: str
    frozen_checksums_matched: bool


class PaperAccountResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_uid: str
    risk_account_uid: str
    initial_capital: str
    available_cash: str
    reserved_cash: str
    open_position_cost_basis: str
    total_equity: str
    realized_gross_pnl: str
    realized_net_pnl: str
    unrealized_pnl: str | None
    total_charges: str
    peak_equity: str
    drawdown_pct: str
    risk_limit_utilization: dict[str, Any]
    valuation_timestamp: datetime | None
    valuation_freshness_status: str
    paper_only: bool
    execution_authorized: bool


class PaginationMeta(BaseModel):
    total: int
    limit: int
    offset: int


class PaperPositionItem(BaseModel):
    position_uid: str
    contract_symbol: str
    direction: str
    status: str
    open_qty: int
    lot_size: int
    entry_price: str
    current_executable_bid: str | None
    stop_loss_price: str
    target_price: str
    unrealized_pnl_inr: str | None
    realized_pnl_inr: str
    holding_duration_seconds: float
    quote_freshness_status: str
    opened_at: datetime
    closed_at: datetime | None


class PaperPositionListResponse(BaseModel):
    account_uid: str
    pagination: PaginationMeta
    items: list[PaperPositionItem]


class PaperAuthorizeRequest(BaseModel):
    account_uid: str = Field(default="PAPER_DEFAULT", min_length=3, max_length=64)
    session_date_ist: date | None = None
    expires_at_utc: datetime | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class PaperRevokeRequest(BaseModel):
    account_uid: str = Field(default="PAPER_DEFAULT", min_length=3, max_length=64)
    session_date_ist: date | None = None
    reason: str = Field(min_length=3, max_length=256)
    idempotency_key: str | None = Field(default=None, max_length=128)


class PaperManualExitRequest(BaseModel):
    account_uid: str = Field(default="PAPER_DEFAULT", min_length=3, max_length=64)
    reason: str = Field(default="OPERATOR_MANUAL_EXIT", min_length=3, max_length=256)
    idempotency_key: str | None = Field(default=None, max_length=128)


class PaperReconcileRequest(BaseModel):
    account_uid: str = Field(default="PAPER_DEFAULT", min_length=3, max_length=64)
    session_date_ist: date | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class PaperKillSwitchRequest(BaseModel):
    account_uid: str = Field(default="PAPER_DEFAULT", min_length=3, max_length=64)
    action: str = Field(default="HALT", pattern="^(HALT|RESET)$")
    reason: str = Field(min_length=3, max_length=256)
    idempotency_key: str | None = Field(default=None, max_length=128)


# ---------------------------------------------------------------------------
# Read-only endpoints (Authenticated)
# ---------------------------------------------------------------------------


@router.get("/status", response_model=PaperStatusResponse)
def get_paper_status(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> PaperStatusResponse:
    _validate_account_uid(account_uid)
    s = get_settings()
    now = datetime.now(timezone.utc)
    ist_now = now.astimezone(IST)
    today_ist = ist_now.date()
    cfg, _ = load_risk_config()

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    sess = db.execute(
        select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == today_ist)
    ).scalar_one_or_none()
    feed = db.execute(select(LiveFeedHealth).order_by(LiveFeedHealth.recorded_at.desc()).limit(1)).scalar_one_or_none()

    reasons: list[str] = []
    if s.LIVE_TRADING_ENABLED or s.FYERS_ORDER_EXECUTION_ENABLED:
        reasons.append("REAL_EXECUTION_SAFETY_LOCK_VIOLATION")
    if not s.PAPER_TRADING_ENABLED:
        reasons.append("PAPER_TRADING_DISABLED")
    if not s.PAPER_SESSION_AUTHORIZED:
        reasons.append("PAPER_SESSION_AUTHORIZED_FALSE")
    if not is_nse_trading_day(today_ist):
        reasons.append("NON_TRADING_DAY")

    sess_auth_ok = False
    if sess is None:
        reasons.append("PAPER_SESSION_NOT_AUTHORIZED")
    else:
        if sess.revoked:
            reasons.append("PAPER_SESSION_REVOKED")
        elif sess.expires_at is not None and now >= (sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)):
            reasons.append("PAPER_SESSION_EXPIRED")
        elif sess.status not in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION", "ACTIVE"):
            reasons.append(f"SESSION_STATE_{sess.status}")
        else:
            sess_auth_ok = True

    open_cnt = 0
    unres_cnt = 0
    if acc is not None:
        open_cnt = int(
            db.execute(
                select(func.count(PaperPosition.id)).where(
                    PaperPosition.account_id == acc.id,
                    PaperPosition.status.in_(("OPEN", "PENDING_EXIT")),
                )
            ).scalar()
            or 0
        )
        unres_cnt = int(
            db.execute(
                select(func.count(PaperPosition.id)).where(
                    PaperPosition.account_id == acc.id,
                    PaperPosition.status == "UNRESOLVED_EXIT",
                )
            ).scalar()
            or 0
        )
        if unres_cnt > 0:
            reasons.append("UNRESOLVED_EXPOSURE_PRESENT")

    latest_recon = db.execute(
        select(PaperReconciliationReport)
        .where(PaperReconciliationReport.account_uid == account_uid)
        .order_by(PaperReconciliationReport.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if latest_recon is not None and latest_recon.status == "FAILED" and not latest_recon.resolved:
        reasons.append("UNRESOLVED_LEDGER_RECONCILIATION_FAILURE")

    checksums = verify_frozen_artifact_checksums()
    if not checksums["all_matched"]:
        reasons.append("FROZEN_ARTIFACT_CHECKSUM_MISMATCH")

    return PaperStatusResponse(
        paper_trading_enabled=s.PAPER_TRADING_ENABLED,
        paper_session_authorized_flag=s.PAPER_SESSION_AUTHORIZED,
        live_trading_enabled=s.LIVE_TRADING_ENABLED,
        fyers_order_execution_enabled=s.FYERS_ORDER_EXECUTION_ENABLED,
        trading_date_ist=today_ist.isoformat(),
        session_lifecycle_state=sess.status if sess is not None else "NOT_AUTHORIZED",
        session_authorized=sess_auth_ok,
        session_expires_at=sess.expires_at if sess is not None else None,
        market_data_feed_status=feed.feed_status if feed is not None else "UNAVAILABLE",
        entry_eligible=len(reasons) == 0,
        entry_blocking_reasons=reasons,
        open_position_count=open_cnt,
        unresolved_exposure_count=unres_cnt,
        reconciliation_status=latest_recon.status if latest_recon is not None else None,
        frozen_model_uid=cfg.frozen_ml_pin.model_uid,
        frozen_policy_version=cfg.frozen_ml_pin.policy_version,
        frozen_checksums_matched=bool(checksums["all_matched"]),
    )


@router.get("/account", response_model=PaperAccountResponse)
def get_paper_account(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> PaperAccountResponse:
    acc = _get_account_or_404(db, account_uid)
    cfg, _ = load_risk_config()
    now = datetime.now(timezone.utc)
    net_realized = Decimal(str(acc.realized_pnl)) - Decimal(str(acc.total_charges_inr))

    active_pos = list(
        db.execute(
            select(PaperPosition).where(PaperPosition.account_id == acc.id, PaperPosition.status.in_(ACTIVE_POSITION_STATUSES))
        ).scalars().all()
    )
    stale = False
    latest_val_ts: datetime | None = None
    for p in active_pos:
        if latest_val_ts is None or (p.updated_at and p.updated_at > latest_val_ts):
            latest_val_ts = p.updated_at
        if p.last_mark_price is None or (now - (p.updated_at if p.updated_at.tzinfo else p.updated_at.replace(tzinfo=timezone.utc))).total_seconds() > 60.0:
            stale = True

    return PaperAccountResponse(
        account_uid=acc.account_uid,
        risk_account_uid=acc.risk_account_uid,
        initial_capital=_dec_str(acc.initial_capital) or "0.0000",
        available_cash=_dec_str(acc.available_cash) or "0.0000",
        reserved_cash=_dec_str(acc.reserved_capital) or "0.0000",
        open_position_cost_basis=_dec_str(acc.position_cost_basis) or "0.0000",
        total_equity=_dec_str(acc.total_equity) or "0.0000",
        realized_gross_pnl=_dec_str(acc.realized_pnl) or "0.0000",
        realized_net_pnl=_dec_str(net_realized) or "0.0000",
        unrealized_pnl=None if (active_pos and stale) else (_dec_str(acc.unrealized_pnl) or "0.0000"),
        total_charges=_dec_str(acc.total_charges_inr) or "0.0000",
        peak_equity=_dec_str(acc.peak_equity) or "0.0000",
        drawdown_pct=str(acc.current_drawdown_pct),
        risk_limit_utilization={
            "open_positions": acc.open_positions_count,
            "max_open_positions": cfg.capital.max_open_positions,
            "daily_trades": acc.daily_trades_count,
            "max_trades_per_session": cfg.capital.max_trades_per_session,
            "daily_realized_pnl": _dec_str(acc.daily_realized_pnl),
            "weekly_realized_pnl": _dec_str(acc.weekly_realized_pnl),
        },
        valuation_timestamp=latest_val_ts or acc.updated_at,
        valuation_freshness_status="NO_OPEN_POSITIONS" if not active_pos else ("STALE" if stale else "FRESH"),
        paper_only=acc.paper_only,
        execution_authorized=acc.execution_authorized,
    )


@router.get("/positions", response_model=PaperPositionListResponse)
def get_paper_positions(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> PaperPositionListResponse:
    acc = _get_account_or_404(db, account_uid)
    now = datetime.now(timezone.utc)
    s = get_settings()

    q = select(PaperPosition).where(PaperPosition.account_id == acc.id)
    if status:
        q = q.where(PaperPosition.status == status)
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0)
    rows = list(db.execute(q.order_by(PaperPosition.id.desc()).offset(offset).limit(limit)).scalars().all())

    items: list[PaperPositionItem] = []
    for p in rows:
        cur_bid: str | None = None
        fresh_status = "CLOSED" if p.status == "CLOSED" else "UNAVAILABLE"
        if p.status != "CLOSED" and p.instrument_id is not None:
            qt_row = db.execute(
                select(OptionQuote)
                .where(OptionQuote.instrument_id == p.instrument_id, OptionQuote.data_source == "FYERS_LIVE_V3")
                .order_by(OptionQuote.exchange_timestamp.desc(), OptionQuote.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if qt_row is not None and qt_row.bid_price is not None:
                ex_ts = qt_row.exchange_timestamp if qt_row.exchange_timestamp.tzinfo else qt_row.exchange_timestamp.replace(tzinfo=timezone.utc)
                age = (now - ex_ts).total_seconds()
                cur_bid = _dec_str(qt_row.bid_price)
                fresh_status = "FRESH" if age <= s.PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS else "STALE"

        opened = p.opened_at if p.opened_at.tzinfo else p.opened_at.replace(tzinfo=timezone.utc)
        end_ref = (p.closed_at if (p.closed_at and p.closed_at.tzinfo) else (p.closed_at.replace(tzinfo=timezone.utc) if p.closed_at else now))
        dur = max(0.0, (end_ref - opened).total_seconds())
        items.append(
            PaperPositionItem(
                position_uid=p.position_uid,
                contract_symbol=p.contract_symbol,
                direction=p.direction,
                status=p.status,
                open_qty=p.open_qty,
                lot_size=p.lot_size,
                entry_price=_dec_str(p.avg_entry_price) or "0.0000",
                current_executable_bid=cur_bid,
                stop_loss_price=_dec_str(p.stop_loss_price) or "0.0000",
                target_price=_dec_str(p.target_price) or "0.0000",
                unrealized_pnl_inr=None if (p.status != "CLOSED" and fresh_status != "FRESH") else _dec_str(p.unrealized_pnl_inr),
                realized_pnl_inr=_dec_str(p.realized_pnl_inr) or "0.0000",
                holding_duration_seconds=round(dur, 2),
                quote_freshness_status=fresh_status,
                opened_at=p.opened_at,
                closed_at=p.closed_at,
            )
        )
    return PaperPositionListResponse(account_uid=acc.account_uid, pagination=PaginationMeta(total=total, limit=limit, offset=offset), items=items)


@router.get("/orders")
def get_paper_orders(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    status: str | None = Query(default=None),
    session_date_ist: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, account_uid)
    q = select(PaperOrder).where(PaperOrder.account_id == acc.id)
    if status:
        q = q.where(PaperOrder.status == status)
    if session_date_ist is not None:
        s_utc = datetime.combine(session_date_ist, time(0, 0), tzinfo=IST).astimezone(timezone.utc)
        e_utc = datetime.combine(session_date_ist, time(23, 59, 59), tzinfo=timezone.utc)
        q = q.where(PaperOrder.created_at >= s_utc, PaperOrder.created_at <= e_utc)
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0)
    rows = list(db.execute(q.order_by(PaperOrder.id.desc()).offset(offset).limit(limit)).scalars().all())
    return {
        "account_uid": acc.account_uid,
        "pagination": {"total": total, "limit": limit, "offset": offset},
        "items": [
            {
                "order_uid": o.order_uid,
                "contract_symbol": o.contract_symbol,
                "side": o.side,
                "order_type": o.order_type,
                "requested_qty": o.requested_qty,
                "lot_size": o.lot_size,
                "status": o.status,
                "rejection_reason": o.rejection_reason,
                "quote_timestamp": o.quote_timestamp,
                "provenance_json": o.provenance_json,
                "paper_only": o.paper_only,
                "execution_authorized": o.execution_authorized,
                "created_at": o.created_at,
            }
            for o in rows
        ],
    }


@router.get("/fills")
def get_paper_fills(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    session_date_ist: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, account_uid)
    q = select(PaperFill).where(PaperFill.account_id == acc.id)
    if session_date_ist is not None:
        s_utc = datetime.combine(session_date_ist, time(0, 0), tzinfo=IST).astimezone(timezone.utc)
        e_utc = datetime.combine(session_date_ist, time(23, 59, 59), tzinfo=timezone.utc)
        q = q.where(PaperFill.fill_timestamp >= s_utc, PaperFill.fill_timestamp <= e_utc)
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0)
    rows = list(db.execute(q.order_by(PaperFill.id.desc()).offset(offset).limit(limit)).scalars().all())
    return {
        "account_uid": acc.account_uid,
        "pagination": {"total": total, "limit": limit, "offset": offset},
        "items": [
            {
                "fill_uid": f.fill_uid,
                "contract_symbol": f.contract_symbol,
                "side": f.side,
                "fill_qty": f.fill_qty,
                "fill_price": _dec_str(f.fill_price),
                "gross_value_inr": _dec_str(f.gross_value_inr),
                "slippage_inr": _dec_str(f.slippage_inr),
                "charges_inr": _dec_str(f.charges_inr),
                "quote_event_uid": f.quote_event_uid,
                "quote_timestamp": f.quote_timestamp,
                "fill_timestamp": f.fill_timestamp,
            }
            for f in rows
        ],
    }


@router.get("/trades")
def get_paper_trades(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    session_date_ist: date | None = Query(default=None),
    exit_reason: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, account_uid)
    q = select(PaperTrade).where(PaperTrade.account_id == acc.id)
    if session_date_ist is not None:
        q = q.where(PaperTrade.session_date_ist == session_date_ist)
    if exit_reason:
        q = q.where(PaperTrade.exit_reason == exit_reason)
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0)
    rows = list(db.execute(q.order_by(PaperTrade.id.desc()).offset(offset).limit(limit)).scalars().all())
    return {
        "account_uid": acc.account_uid,
        "pagination": {"total": total, "limit": limit, "offset": offset},
        "items": [
            {
                "trade_uid": t.trade_uid,
                "contract_symbol": t.contract_symbol,
                "direction": t.direction,
                "qty": t.qty,
                "entry_price": _dec_str(t.entry_price),
                "exit_price": _dec_str(t.exit_price),
                "gross_pnl_inr": _dec_str(t.gross_pnl_inr),
                "total_charges_inr": _dec_str(t.total_charges_inr),
                "net_pnl_inr": _dec_str(t.net_pnl_inr),
                "exit_reason": t.exit_reason,
                "strategy_name": t.strategy_name,
                "ml_model_uid": t.ml_model_uid,
                "entry_quote_uid": t.entry_quote_uid,
                "exit_quote_uid": t.exit_quote_uid,
                "session_date_ist": t.session_date_ist.isoformat(),
                "opened_at": t.opened_at,
                "closed_at": t.closed_at,
            }
            for t in rows
        ],
    }


@router.get("/sessions")
def get_paper_sessions(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _validate_account_uid(account_uid)
    q = select(PaperSession).where(PaperSession.account_uid == account_uid)
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0)
    rows = list(db.execute(q.order_by(PaperSession.session_date_ist.desc()).offset(offset).limit(limit)).scalars().all())
    return {
        "account_uid": account_uid,
        "pagination": {"total": total, "limit": limit, "offset": offset},
        "items": [
            {
                "session_uid": s.session_uid,
                "session_date_ist": s.session_date_ist.isoformat(),
                "status": s.status,
                "authorized_by": s.authorized_by,
                "authorized_at": s.authorized_at,
                "expires_at": s.expires_at,
                "revoked": s.revoked,
                "revoked_reason": s.revoked_reason,
                "reconciliation_status": s.reconciliation_status,
                "paper_only": s.paper_only,
                "execution_authorized": s.execution_authorized,
            }
            for s in rows
        ],
    }


@router.get("/daily-summary")
def get_paper_daily_summary(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    session_date_ist: date | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, account_uid)
    q = select(PaperDailySummary).where(PaperDailySummary.account_id == acc.id)
    if session_date_ist is not None:
        q = q.where(PaperDailySummary.session_date_ist == session_date_ist)
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0)
    rows = list(db.execute(q.order_by(PaperDailySummary.session_date_ist.desc()).offset(offset).limit(limit)).scalars().all())
    return {
        "account_uid": acc.account_uid,
        "pagination": {"total": total, "limit": limit, "offset": offset},
        "items": [
            {
                "session_date_ist": d.session_date_ist.isoformat(),
                "opening_equity_inr": _dec_str(d.opening_equity_inr),
                "closing_equity_inr": _dec_str(d.closing_equity_inr),
                "realized_pnl_inr": _dec_str(d.realized_pnl_inr),
                "unrealized_pnl_inr": _dec_str(d.unrealized_pnl_inr),
                "total_charges_inr": _dec_str(d.total_charges_inr),
                "trades_count": d.trades_count,
                "winning_trades": d.winning_trades,
                "losing_trades": d.losing_trades,
                "win_rate": round(d.winning_trades / d.trades_count, 4) if d.trades_count > 0 else None,
                "max_drawdown_pct": str(d.max_drawdown_pct),
            }
            for d in rows
        ],
    }


@router.get("/reconciliation")
def get_paper_reconciliation(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _validate_account_uid(account_uid)
    q = select(PaperReconciliationReport).where(PaperReconciliationReport.account_uid == account_uid)
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0)
    rows = list(db.execute(q.order_by(PaperReconciliationReport.id.desc()).offset(offset).limit(limit)).scalars().all())
    return {
        "account_uid": account_uid,
        "pagination": {"total": total, "limit": limit, "offset": offset},
        "items": [
            {
                "report_uid": r.report_uid,
                "session_date_ist": r.session_date_ist.isoformat(),
                "status": r.status,
                "mismatches": r.mismatches_json,
                "resolved": r.resolved,
                "resolved_by": r.resolved_by,
                "resolved_at": r.resolved_at,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.get("/equity-curve")
def get_paper_equity_curve(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, account_uid)
    rows = list(
        db.execute(
            select(PaperDailySummary)
            .where(PaperDailySummary.account_id == acc.id)
            .order_by(PaperDailySummary.session_date_ist.asc())
        ).scalars().all()
    )
    return {
        "account_uid": acc.account_uid,
        "fabricated_points": False,
        "points": [
            {
                "session_date_ist": d.session_date_ist.isoformat(),
                "opening_equity_inr": _dec_str(d.opening_equity_inr),
                "closing_equity_inr": _dec_str(d.closing_equity_inr),
                "realized_pnl_inr": _dec_str(d.realized_pnl_inr),
                "max_drawdown_pct": str(d.max_drawdown_pct),
            }
            for d in rows
        ],
    }


@router.get("/unresolved-positions")
def get_paper_unresolved_positions(
    account_uid: str = Query(default="PAPER_DEFAULT"),
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, account_uid)
    rows = list(
        db.execute(
            select(PaperPosition)
            .where(PaperPosition.account_id == acc.id, PaperPosition.status == "UNRESOLVED_EXIT")
            .order_by(PaperPosition.id.desc())
        ).scalars().all()
    )
    items = []
    for p in rows:
        last_evt = db.execute(
            select(PaperPositionEvent)
            .where(PaperPositionEvent.position_id == p.id)
            .order_by(PaperPositionEvent.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        items.append(
            {
                "position_uid": p.position_uid,
                "contract_symbol": p.contract_symbol,
                "open_qty": p.open_qty,
                "last_valid_mark_price": _dec_str(p.last_mark_price),
                "last_updated_at": p.updated_at,
                "reason": (last_evt.details_json.get("reason") if last_evt else "UNRESOLVED_EXPOSURE"),
                "recovery_status": p.status,
            }
        )
    return {"account_uid": acc.account_uid, "count": len(items), "items": items}


# ---------------------------------------------------------------------------
# Authenticated Operator Endpoints (POST)
# ---------------------------------------------------------------------------


@router.post("/session/authorize")
def post_authorize_paper_session(
    req: PaperAuthorizeRequest,
    operator_id: str = Depends(require_risk_auth),
    x_risk_auth_token: str = Header(default=""),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _validate_account_uid(req.account_uid)
    now = datetime.now(timezone.utc)
    sess_date = req.session_date_ist or now.astimezone(IST).date()
    if not is_nse_trading_day(sess_date):
        raise HTTPException(status_code=400, detail=f"NON_TRADING_DAY:{sess_date.isoformat()}")

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == req.account_uid)).scalar_one_or_none()
    if acc is not None:
        unres_cnt = int(
            db.execute(
                select(func.count(PaperPosition.id)).where(
                    PaperPosition.account_id == acc.id, PaperPosition.status == "UNRESOLVED_EXIT"
                )
            ).scalar()
            or 0
        )
        if unres_cnt > 0:
            raise HTTPException(status_code=409, detail="PRIOR_SESSION_UNRESOLVED_EXPOSURE_BLOCKED")

    failed_recon = db.execute(
        select(PaperReconciliationReport)
        .where(
            PaperReconciliationReport.account_uid == req.account_uid,
            PaperReconciliationReport.status == "FAILED",
            PaperReconciliationReport.resolved.is_(False),
        )
        .limit(1)
    ).scalar_one_or_none()
    if failed_recon is not None:
        raise HTTPException(status_code=409, detail="UNRESOLVED_LEDGER_RECONCILIATION_FAILURE")

    try:
        sess = authorize_paper_session(
            db,
            account_uid=req.account_uid,
            session_date_ist=sess_date,
            operator_id=operator_id,
            operator_api_key=x_risk_auth_token,
            expires_at_utc=req.expires_at_utc,
            as_of_timestamp=now,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    return {
        "session_uid": sess.session_uid,
        "account_uid": sess.account_uid,
        "session_date_ist": sess.session_date_ist.isoformat(),
        "status": sess.status,
        "authorized_by": sess.authorized_by,
        "expires_at": sess.expires_at,
        "paper_only": sess.paper_only,
        "execution_authorized": sess.execution_authorized,
        "idempotency_key": req.idempotency_key,
    }


@router.post("/session/revoke")
def post_revoke_paper_session(
    req: PaperRevokeRequest,
    operator_id: str = Depends(require_risk_auth),
    x_risk_auth_token: str = Header(default=""),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _validate_account_uid(req.account_uid)
    now = datetime.now(timezone.utc)
    sess_date = req.session_date_ist or now.astimezone(IST).date()
    try:
        sess = revoke_paper_session(
            db,
            account_uid=req.account_uid,
            session_date_ist=sess_date,
            operator_id=operator_id,
            operator_api_key=x_risk_auth_token,
            reason=req.reason,
            as_of_timestamp=now,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {
        "session_uid": sess.session_uid,
        "account_uid": sess.account_uid,
        "session_date_ist": sess.session_date_ist.isoformat(),
        "status": sess.status,
        "revoked": sess.revoked,
        "revoked_reason": sess.revoked_reason,
        "safe_exits_preserved": True,
        "idempotency_key": req.idempotency_key,
    }


@router.post("/positions/{position_id}/exit")
def post_manual_paper_exit(
    position_id: str,
    req: PaperManualExitRequest,
    operator_id: str = Depends(require_risk_auth),
    x_risk_auth_token: str = Header(default=""),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, req.account_uid)
    pos = db.execute(
        select(PaperPosition).where(PaperPosition.position_uid == position_id, PaperPosition.account_id == acc.id)
    ).scalar_one_or_none()
    if pos is None:
        raise HTTPException(status_code=404, detail=f"PAPER_POSITION_NOT_FOUND:{position_id}")

    res = execute_manual_paper_exit(
        db,
        account_uid=acc.account_uid,
        position_uid=pos.position_uid,
        authorized_by=operator_id,
        operator_api_key=x_risk_auth_token,
    )
    return {**res, "operator_id": operator_id, "requested_reason": req.reason, "idempotency_key": req.idempotency_key}


@router.post("/reconcile")
def post_paper_reconcile(
    req: PaperReconcileRequest,
    operator_id: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_account_or_404(db, req.account_uid)
    now = datetime.now(timezone.utc)
    sess_date = req.session_date_ist or now.astimezone(IST).date()
    res = reconcile_daily_ledger(db, account_uid=req.account_uid, session_date_ist=sess_date, as_of_timestamp=now)
    return {**res, "operator_id": operator_id, "idempotency_key": req.idempotency_key}


@router.post("/kill-switch")
def post_paper_kill_switch(
    req: PaperKillSwitchRequest,
    operator_id: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    acc = _get_account_or_404(db, req.account_uid)
    if req.action == "HALT":
        ks_state = trigger_kill_switch_halt(
            db,
            account_uid=acc.risk_account_uid,
            new_state="MANUAL_HALT",
            reason=req.reason,
            authorized_by=operator_id,
        )
    else:
        ks_state = reset_kill_switch(
            db,
            account_uid=acc.risk_account_uid,
            reason=req.reason,
            authorized_by=operator_id,
        )
    return {
        "paper_account_uid": acc.account_uid,
        "risk_account_uid": ks_state.account_uid,
        "state": ks_state.state,
        "reason": ks_state.reason,
        "updated_by": ks_state.updated_by,
        "updated_at": ks_state.updated_at,
        "safe_exits_preserved": True,
        "idempotency_key": req.idempotency_key,
    }
