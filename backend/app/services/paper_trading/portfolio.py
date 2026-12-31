from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.paper_trading import (
    PaperAccount,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PaperTrade,
)
from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig, load_risk_config

IST = ZoneInfo("Asia/Kolkata")
QUANT = Decimal("0.0001")
PCT_QUANT = Decimal("0.000001")


class PaperAccountingError(ValueError):
    """Raised when a paper account violates monetary accounting invariants."""


class PaperAuthorizationError(PermissionError):
    """Raised when paper trading is disabled or real execution flags are unsafe."""


class DuplicateReservationError(ValueError):
    """Raised when a duplicate capital reservation idempotency key is submitted."""


class InsufficientCapitalError(ValueError):
    """Raised when available cash is insufficient for a capital reservation."""


class RiskLimitBreachedError(ValueError):
    """Raised when authoritative RiskConfig limits prevent reservation."""


def _d(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(QUANT, rounding=ROUND_HALF_UP)


def _ist_day_and_week(ts_utc: datetime) -> tuple[date, date]:
    dt = ts_utc if ts_utc.tzinfo else ts_utc.replace(tzinfo=timezone.utc)
    ist_date = dt.astimezone(IST).date()
    week_start = ist_date - timedelta(days=ist_date.weekday())
    return ist_date, week_start


def check_paper_authorization(settings: Settings | None = None) -> tuple[bool, str | None]:
    """Verify paper trading is explicitly authorized and real broker execution remains disabled."""
    s = settings or get_settings()
    if s.LIVE_TRADING_ENABLED or s.FYERS_ORDER_EXECUTION_ENABLED:
        return False, "REAL_EXECUTION_SAFETY_LOCK_VIOLATION"
    if not s.PAPER_TRADING_ENABLED:
        return False, "PAPER_TRADING_DISABLED"
    return True, None


def check_paper_session_authorization(settings: Settings | None = None) -> tuple[bool, str | None]:
    """Verify explicit paper session authorization separate from PAPER_TRADING_ENABLED."""
    ok, err = check_paper_authorization(settings)
    if not ok:
        return False, err
    s = settings or get_settings()
    if not s.PAPER_SESSION_AUTHORIZED:
        return False, "PAPER_SESSION_NOT_AUTHORIZED"
    return True, None


def assert_account_invariants(acc: PaperAccount) -> None:
    """
    Enforce exact Decimal accounting invariants:
      1. available_cash >= 0, reserved_capital >= 0, position_cost_basis >= 0, initial_capital > 0
      2. available_cash + reserved_capital + position_cost_basis == initial_capital + realized_pnl - total_charges_inr
      3. total_equity == available_cash + reserved_capital + position_cost_basis + unrealized_pnl
    """
    init_cap = _d(acc.initial_capital)
    avail = _d(acc.available_cash)
    res = _d(acc.reserved_capital)
    cost = _d(acc.position_cost_basis)
    realized = _d(acc.realized_pnl)
    unrealized = _d(acc.unrealized_pnl)
    charges = _d(acc.total_charges_inr)
    equity = _d(acc.total_equity)

    if init_cap <= Decimal("0"):
        raise PaperAccountingError("initial_capital must be positive")
    if avail < Decimal("0") or res < Decimal("0") or cost < Decimal("0"):
        raise PaperAccountingError("cash/reserved/cost balances cannot be negative")

    lhs_cash = avail + res + cost
    rhs_cash = init_cap + realized - charges
    if abs(lhs_cash - rhs_cash) > Decimal("0.0100"):
        raise PaperAccountingError(f"Cash conservation mismatch: {lhs_cash} != {rhs_cash}")

    expected_eq = lhs_cash + unrealized
    if abs(equity - expected_eq) > Decimal("0.0100"):
        raise PaperAccountingError(f"Equity mismatch: {equity} != {expected_eq}")


def _rollover_ist_windows(acc: PaperAccount, as_of_utc: datetime) -> None:
    ist_date, week_start = _ist_day_and_week(as_of_utc)
    if acc.current_session_date_ist is None or ist_date > acc.current_session_date_ist:
        acc.daily_realized_pnl = Decimal("0.0000")
        acc.daily_trades_count = 0
        acc.current_session_date_ist = ist_date
    if acc.current_week_start_ist is None or week_start > acc.current_week_start_ist:
        acc.weekly_realized_pnl = Decimal("0.0000")
        acc.current_week_start_ist = week_start


def _update_equity_and_drawdown(acc: PaperAccount) -> None:
    total_eq = _d(acc.available_cash) + _d(acc.reserved_capital) + _d(acc.position_cost_basis) + _d(acc.unrealized_pnl)
    acc.total_equity = total_eq
    if total_eq > _d(acc.peak_equity):
        acc.peak_equity = total_eq
    peak = _d(acc.peak_equity)
    if peak > Decimal("0"):
        dd = max(Decimal("0"), (peak - total_eq) / peak).quantize(PCT_QUANT, rounding=ROUND_HALF_UP)
        acc.current_drawdown_pct = dd


def sync_risk_capital_account(db: Session, acc: PaperAccount, *, as_of_utc: datetime | None = None) -> None:
    """Keep linked RiskCapitalAccount synchronized with authoritative PaperAccount state."""
    risk_acc = db.execute(
        select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == acc.risk_account_uid)
    ).scalar_one_or_none()
    if risk_acc is None:
        return
    now = as_of_utc or datetime.now(timezone.utc)
    net_realized = _d(acc.realized_pnl) - _d(acc.total_charges_inr)
    risk_acc.available_cash = float(_d(acc.available_cash))
    risk_acc.reserved_capital = float(_d(acc.reserved_capital))
    risk_acc.used_capital = float(_d(acc.position_cost_basis))
    risk_acc.realized_pnl = float(net_realized)
    risk_acc.unrealized_pnl = float(_d(acc.unrealized_pnl))
    risk_acc.total_equity = float(_d(acc.total_equity))
    risk_acc.max_equity = float(_d(acc.peak_equity))
    risk_acc.current_drawdown_pct = float(acc.current_drawdown_pct)
    risk_acc.open_positions_count = int(acc.open_positions_count)
    risk_acc.daily_trades_count = int(acc.daily_trades_count)
    risk_acc.daily_realized_pnl = float(_d(acc.daily_realized_pnl))
    risk_acc.weekly_realized_pnl = float(_d(acc.weekly_realized_pnl))
    risk_acc.updated_at = now


def _lock_paper_account(db: Session, account_uid: str, *, lock_timeout_ms: int = 5000) -> PaperAccount:
    q = select(PaperAccount).where(PaperAccount.account_uid == account_uid)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text(f"SET LOCAL lock_timeout = '{int(lock_timeout_ms)}ms'"))
        q = q.with_for_update()
    acc = db.execute(q).scalar_one_or_none()
    if acc is None:
        raise ValueError(f"PaperAccount not found: {account_uid}")
    return acc


def get_or_create_paper_account(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    initial_capital: Decimal | float | None = None,
    as_of_timestamp: datetime | None = None,
    risk_cfg: RiskConfig | None = None,
    settings: Settings | None = None,
) -> PaperAccount:
    """
    Idempotently initialize a paper account and linked RiskCapitalAccount.
    Never resets or overwrites an existing account balance.
    """
    existing = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if existing is not None:
        return existing

    s = settings or get_settings()
    cfg, _ = (risk_cfg, "") if risk_cfg is not None else load_risk_config()
    cap_val = _d(initial_capital if initial_capital is not None else s.PAPER_TRADING_DEFAULT_CAPITAL_INR)
    if cap_val <= Decimal("0"):
        raise PaperAccountingError("initial_capital must be > 0")

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    ist_date, week_start = _ist_day_and_week(now)
    risk_uid = f"RISK_{account_uid}"

    risk_acc = db.execute(select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == risk_uid)).scalar_one_or_none()
    if risk_acc is None:
        risk_acc = RiskCapitalAccount(
            account_uid=risk_uid,
            config_version=cfg.version,
            initial_capital=float(cap_val),
            available_cash=float(cap_val),
            reserved_capital=0.0,
            used_capital=0.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            total_equity=float(cap_val),
            max_equity=float(cap_val),
            current_drawdown_pct=0.0,
            open_positions_count=0,
            daily_trades_count=0,
            daily_realized_pnl=0.0,
            weekly_realized_pnl=0.0,
            consecutive_losses=0,
            research_only=True,
            execution_authorized=False,
        )
        db.add(risk_acc)

    acc = PaperAccount(
        account_uid=account_uid,
        risk_account_uid=risk_uid,
        risk_config_version=cfg.version,
        initial_capital=cap_val,
        available_cash=cap_val,
        reserved_capital=Decimal("0.0000"),
        position_cost_basis=Decimal("0.0000"),
        realized_pnl=Decimal("0.0000"),
        unrealized_pnl=Decimal("0.0000"),
        total_equity=cap_val,
        total_charges_inr=Decimal("0.0000"),
        peak_equity=cap_val,
        current_drawdown_pct=Decimal("0.000000"),
        daily_realized_pnl=Decimal("0.0000"),
        weekly_realized_pnl=Decimal("0.0000"),
        daily_trades_count=0,
        open_positions_count=0,
        current_session_date_ist=ist_date,
        current_week_start_ist=week_start,
        paper_only=True,
        execution_authorized=False,
    )
    assert_account_invariants(acc)
    db.add(acc)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing_after = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
        if existing_after is not None:
            return existing_after
        raise
    db.refresh(acc)
    return acc


def reserve_capital(
    db: Session,
    *,
    account_uid: str,
    reservation_uid: str,
    amount_inr: Decimal | float,
    contract_symbol: str,
    side: str = "BUY",
    requested_qty: int = 0,
    lot_size: int = 1,
    as_of_timestamp: datetime | None = None,
    risk_cfg: RiskConfig | None = None,
    settings: Settings | None = None,
    provenance_json: dict[str, Any] | None = None,
) -> PaperOrder:
    """
    Atomically reserve virtual capital from available_cash -> reserved_capital
    while enforcing authoritative RiskConfig limits and DB-level idempotency.
    """
    s = settings or get_settings()
    auth_ok, auth_err = check_paper_authorization(s)
    if not auth_ok:
        raise PaperAuthorizationError(auth_err or "PAPER_TRADING_UNAUTHORIZED")

    amt = _d(amount_inr)
    if amt <= Decimal("0"):
        raise PaperAccountingError("Reservation amount must be positive")

    cfg, _ = (risk_cfg, "") if risk_cfg is not None else load_risk_config()
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    try:
        acc = _lock_paper_account(db, account_uid)
        _rollover_ist_windows(acc, now)

        existing_ord = db.execute(
            select(PaperOrder).where(
                PaperOrder.account_id == acc.id,
                PaperOrder.idempotency_key == reservation_uid,
            )
        ).scalar_one_or_none()
        if existing_ord is not None:
            raise DuplicateReservationError(f"Duplicate reservation key: {reservation_uid}")

        if acc.open_positions_count >= cfg.capital.max_open_positions:
            raise RiskLimitBreachedError("MAX_OPEN_POSITIONS_REACHED")
        if acc.daily_trades_count >= cfg.capital.max_trades_per_session:
            raise RiskLimitBreachedError("MAX_TRADES_PER_SESSION_REACHED")

        init_cap = _d(acc.initial_capital)
        if _d(acc.daily_realized_pnl) <= -(init_cap * _d(cfg.capital.max_daily_loss_pct)):
            raise RiskLimitBreachedError("MAX_DAILY_LOSS_REACHED")
        if _d(acc.weekly_realized_pnl) <= -(init_cap * _d(cfg.capital.max_weekly_loss_pct)):
            raise RiskLimitBreachedError("MAX_WEEKLY_LOSS_REACHED")
        if Decimal(str(acc.current_drawdown_pct)) >= Decimal(str(cfg.capital.max_portfolio_drawdown_pct)):
            raise RiskLimitBreachedError("MAX_PORTFOLIO_DRAWDOWN_REACHED")

        if _d(acc.available_cash) < amt:
            raise InsufficientCapitalError(f"Available cash {_d(acc.available_cash)} < required {amt}")

        new_exposure = _d(acc.reserved_capital) + _d(acc.position_cost_basis) + amt
        max_exposure = _d(acc.total_equity) * Decimal(str(cfg.capital.max_capital_exposure_pct))
        if new_exposure > max_exposure:
            raise RiskLimitBreachedError("MAX_CAPITAL_EXPOSURE_EXCEEDED")

        acc.available_cash = _d(acc.available_cash) - amt
        acc.reserved_capital = _d(acc.reserved_capital) + amt
        acc.updated_at = now
        _update_equity_and_drawdown(acc)
        assert_account_invariants(acc)

        order = PaperOrder(
            account_id=acc.id,
            order_uid=f"pord_{uuid.uuid4().hex[:16]}",
            idempotency_key=reservation_uid,
            contract_symbol=contract_symbol,
            side=side,
            order_type="RESERVATION",
            requested_qty=requested_qty,
            lot_size=lot_size,
            reserved_amount_inr=amt,
            status="RESERVED",
            decision_timestamp=now,
            eligible_at=now,
            provenance_json=provenance_json or {},
            paper_only=True,
            execution_authorized=False,
        )
        db.add(order)
        sync_risk_capital_account(db, acc, as_of_utc=now)
        db.commit()
        db.refresh(order)
        return order
    except Exception:
        db.rollback()
        raise


def release_reservation(
    db: Session,
    *,
    account_uid: str,
    reservation_uid: str,
    reason: str = "RELEASED",
    as_of_timestamp: datetime | None = None,
) -> PaperOrder:
    """Atomically release a RESERVED capital hold back to available_cash."""
    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        acc = _lock_paper_account(db, account_uid)
        order = db.execute(
            select(PaperOrder).where(
                PaperOrder.account_id == acc.id,
                PaperOrder.idempotency_key == reservation_uid,
            )
        ).scalar_one_or_none()
        if order is None:
            raise ValueError(f"Reservation not found: {reservation_uid}")
        if order.status != "RESERVED":
            return order

        amt = _d(order.reserved_amount_inr)
        if _d(acc.reserved_capital) < amt:
            raise PaperAccountingError("reserved_capital smaller than reservation amount")

        acc.reserved_capital = _d(acc.reserved_capital) - amt
        acc.available_cash = _d(acc.available_cash) + amt
        acc.updated_at = now
        _update_equity_and_drawdown(acc)
        assert_account_invariants(acc)

        order.status = "CANCELLED"
        order.rejection_reason = reason
        order.updated_at = now
        sync_risk_capital_account(db, acc, as_of_utc=now)
        db.commit()
        db.refresh(order)
        return order
    except Exception:
        db.rollback()
        raise


def reconstruct_portfolio_state(db: Session, *, account_uid: str) -> dict[str, Any]:
    """
    Reconstruct and verify portfolio balances from durable PaperPosition, PaperOrder,
    PaperFill, and PaperTrade records after a process restart.
    """
    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        raise ValueError(f"PaperAccount not found: {account_uid}")

    open_positions = list(
        db.execute(
            select(PaperPosition).where(
                PaperPosition.account_id == acc.id,
                PaperPosition.status.in_(("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT")),
            )
        ).scalars().all()
    )
    active_reservations = list(
        db.execute(select(PaperOrder).where(PaperOrder.account_id == acc.id, PaperOrder.status == "RESERVED")).scalars().all()
    )
    trades = list(db.execute(select(PaperTrade).where(PaperTrade.account_id == acc.id)).scalars().all())
    fills = list(db.execute(select(PaperFill).where(PaperFill.account_id == acc.id)).scalars().all())

    calc_cost_basis = sum((_d(p.cost_basis_inr) for p in open_positions), Decimal("0.0000"))
    calc_unrealized = sum((_d(p.unrealized_pnl_inr) for p in open_positions), Decimal("0.0000"))
    calc_reserved = sum((_d(o.reserved_amount_inr) for o in active_reservations), Decimal("0.0000"))
    calc_realized = sum((_d(t.gross_pnl_inr) for t in trades), Decimal("0.0000"))
    calc_entry_charges = sum((_d(f.charges_inr) for f in fills if f.side == "BUY"), Decimal("0.0000"))
    calc_exit_charges = sum((_d(f.charges_inr) for f in fills if f.side == "SELL"), Decimal("0.0000"))
    calc_charges = calc_entry_charges + calc_exit_charges
    calc_net_realized = calc_realized - calc_charges

    calc_avail = _d(acc.initial_capital) + calc_realized - calc_charges - calc_reserved - calc_cost_basis
    calc_equity = calc_avail + calc_reserved + calc_cost_basis + calc_unrealized

    drift = {
        "available_cash_diff": str(_d(acc.available_cash) - calc_avail),
        "reserved_capital_diff": str(_d(acc.reserved_capital) - calc_reserved),
        "cost_basis_diff": str(_d(acc.position_cost_basis) - calc_cost_basis),
        "total_equity_diff": str(_d(acc.total_equity) - calc_equity),
    }
    assert_account_invariants(acc)
    consistent = all(Decimal(v) == Decimal("0.0000") for v in drift.values())
    return {
        "account_uid": acc.account_uid,
        "invariants_ok": True,
        "reconstructed_matches_ledger": consistent,
        "open_positions_count": len(open_positions),
        "active_reservations_count": len(active_reservations),
        "trades_count": len(trades),
        "fills_count": len(fills),
        "gross_realized_pnl": str(calc_realized),
        "entry_charges_inr": str(calc_entry_charges),
        "exit_charges_inr": str(calc_exit_charges),
        "total_charges_inr": str(calc_charges),
        "net_realized_pnl": str(calc_net_realized),
        "drift": drift,
    }


def check_risk_account_consistency(db: Session, *, account_uid: str) -> dict[str, Any]:
    """Compare PaperAccount balances against its linked RiskCapitalAccount."""
    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        raise ValueError(f"PaperAccount not found: {account_uid}")
    risk_acc = db.execute(
        select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == acc.risk_account_uid)
    ).scalar_one_or_none()
    if risk_acc is None:
        return {"consistent": False, "reason": "MISSING_LINKED_RISK_ACCOUNT"}
    return {
        "consistent": (
            abs(float(acc.initial_capital) - risk_acc.initial_capital) < 0.01
            and abs(float(acc.available_cash) - risk_acc.available_cash) < 0.01
            and abs(float(acc.reserved_capital) - risk_acc.reserved_capital) < 0.01
            and abs(float(acc.total_equity) - risk_acc.total_equity) < 0.01
            and acc.risk_config_version == risk_acc.config_version
            and risk_acc.execution_authorized is False
        ),
        "paper_account_uid": acc.account_uid,
        "risk_account_uid": risk_acc.account_uid,
        "paper_initial_capital": str(acc.initial_capital),
        "risk_initial_capital": risk_acc.initial_capital,
        "risk_config_version": acc.risk_config_version,
    }
