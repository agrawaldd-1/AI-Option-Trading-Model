from __future__ import annotations

import math
import uuid
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.market_data.services.trading_calendar import is_nse_trading_day
from app.models.instrument import Instrument
from app.models.ml import MLResearchDecisionLog
from app.models.options_analysis import OptionQuote
from app.models.paper_trading import (
    PaperAccount,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PaperPositionEvent,
    PaperReconciliationReport,
    PaperSession,
)
from app.models.risk import RiskCapitalAccount, RiskKillSwitchState, RiskTradeProposal
from app.services.backtesting.configuration import load_backtesting_config
from app.services.backtesting.fill_engine import simulate_side_aware_fill
from app.services.paper_trading.portfolio import (
    QUANT,
    _d,
    _lock_paper_account,
    _rollover_ist_windows,
    _update_equity_and_drawdown,
    assert_account_invariants,
    check_paper_authorization,
    sync_risk_capital_account,
)
from app.services.risk.configuration import RiskConfig, load_risk_config

IST = ZoneInfo("Asia/Kolkata")

# Strict execution freshness limit (15s) vs passive quote recorder limit (60s)
DEFAULT_PAPER_EXECUTION_QUOTE_FRESHNESS_SEC = 15.0

ALLOWED_ORDER_TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"RISK_APPROVED", "REJECTED", "CANCELLED"},
    "RISK_APPROVED": {"PENDING_FILL", "REJECTED", "CANCELLED"},
    "PENDING_FILL": {"FILLED", "REJECTED", "CANCELLED", "EXPIRED"},
    "FILLED": set(),
    "REJECTED": set(),
    "CANCELLED": set(),
    "EXPIRED": set(),
}


class InvalidOrderTransitionError(ValueError):
    """Raised when an invalid PaperOrder lifecycle transition is attempted."""


def transition_paper_order(order: PaperOrder, new_status: str, *, reason: str | None = None, now: datetime | None = None) -> None:
    allowed = ALLOWED_ORDER_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        raise InvalidOrderTransitionError(f"Cannot transition PaperOrder from {order.status} to {new_status}")
    order.status = new_status
    if reason is not None:
        order.rejection_reason = reason
    order.updated_at = now or datetime.now(timezone.utc)


def compute_entry_charges_inr(*, entry_price: float, quantity: int, cfg: RiskConfig) -> Decimal:
    """Compute entry-side statutory & brokerage charges (STT is sell-side only)."""
    if quantity <= 0 or entry_price <= 0:
        return Decimal("0.0000")
    tc = cfg.transaction_costs
    buy_turnover = float(entry_price) * int(quantity)
    brokerage = tc.brokerage_per_order_inr
    exchange_txn = buy_turnover * tc.exchange_txn_pct
    sebi = buy_turnover * tc.sebi_turnover_pct
    stamp_duty = buy_turnover * tc.stamp_duty_buy_pct
    gst = (brokerage + exchange_txn + sebi) * tc.gst_on_charges_pct
    return _d(brokerage + exchange_txn + sebi + stamp_duty + gst)


def _reject_audit_order(
    db: Session,
    *,
    acc: PaperAccount,
    idempotency_key: str,
    proposal_uid: str | None,
    ml_log_id: int | None,
    source_episode_key: str | None,
    instrument_id: int | None,
    contract_symbol: str,
    side: str,
    requested_qty: int,
    lot_size: int,
    reason: str,
    decision_ts: datetime,
    now: datetime,
    quote_ts: datetime | None = None,
    status_name: str = "REJECTED",
    provenance_json: dict[str, Any] | None = None,
) -> PaperOrder:
    order = PaperOrder(
        account_id=acc.id,
        order_uid=f"pord_{uuid.uuid4().hex[:16]}",
        idempotency_key=idempotency_key,
        proposal_uid=proposal_uid,
        ml_decision_log_id=ml_log_id,
        source_episode_key=source_episode_key,
        instrument_id=instrument_id,
        contract_symbol=contract_symbol,
        side=side,
        order_type="MARKET_PAPER_ENTRY",
        requested_qty=requested_qty,
        lot_size=lot_size,
        reserved_amount_inr=Decimal("0.0000"),
        status="CREATED",
        decision_timestamp=decision_ts,
        eligible_at=now,
        quote_timestamp=quote_ts,
        provenance_json=provenance_json or {},
        paper_only=True,
        execution_authorized=False,
    )
    if status_name == "EXPIRED":
        transition_paper_order(order, "RISK_APPROVED", now=now)
        transition_paper_order(order, "PENDING_FILL", now=now)
    transition_paper_order(order, status_name, reason=reason, now=now)
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def execute_paper_entry(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    decision_log_id: int,
    proposal_uid: str,
    as_of_timestamp: datetime | None = None,
    execution_freshness_max_seconds: float | None = None,
    require_session_record: bool = False,
    risk_cfg: RiskConfig | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Execute a risk-gated paper option BUY entry from an authoritative LIVE_SHADOW
    decision, approved RiskTradeProposal, and genuine FYERS OptionQuote.
    Never places real broker orders and never fabricates quotes or fills.
    """
    s = settings or get_settings()
    auth_ok, auth_err = check_paper_authorization(s)
    if not auth_ok:
        return {"executed": False, "status": "REJECTED", "reason": auth_err}

    freshness_limit = (
        float(execution_freshness_max_seconds)
        if execution_freshness_max_seconds is not None
        else float(s.PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS)
    )

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cfg, _ = (risk_cfg, "") if risk_cfg is not None else load_risk_config()
    bt_cfg, _ = load_backtesting_config()

    ml_log = db.execute(select(MLResearchDecisionLog).where(MLResearchDecisionLog.id == decision_log_id)).scalar_one_or_none()
    if ml_log is None:
        return {"executed": False, "status": "REJECTED", "reason": "ML_DECISION_LOG_NOT_FOUND"}
    if ml_log.mode != "LIVE_SHADOW":
        return {"executed": False, "status": "REJECTED", "reason": f"NON_LIVE_SHADOW_MODE_REJECTED:{ml_log.mode}"}
    if ml_log.decision not in ("BUY_CE", "BUY_PE") or ml_log.strategy_direction not in ("BUY_CE", "BUY_PE"):
        return {"executed": False, "status": "REJECTED", "reason": f"NON_DIRECTIONAL_ML_DECISION:{ml_log.decision}"}

    pin = cfg.frozen_ml_pin
    if (
        ml_log.model_uid != pin.model_uid
        or ml_log.policy_version != pin.policy_version
        or ml_log.horizon_minutes != pin.horizon_minutes
        or ml_log.raw_movement_score is None
        or not math.isfinite(ml_log.raw_movement_score)
        or ml_log.raw_movement_score < pin.raw_threshold
    ):
        return {"executed": False, "status": "REJECTED", "reason": "FROZEN_ML_PIN_OR_THRESHOLD_FAILED"}

    proposal = db.execute(select(RiskTradeProposal).where(RiskTradeProposal.proposal_uid == proposal_uid)).scalar_one_or_none()
    if proposal is None:
        return {"executed": False, "status": "REJECTED", "reason": "RISK_PROPOSAL_NOT_FOUND"}
    if proposal.status != "RISK_APPROVED" or proposal.execution_authorized:
        return {"executed": False, "status": "REJECTED", "reason": f"RISK_PROPOSAL_NOT_APPROVED:{proposal.status}"}

    inst = db.execute(select(Instrument).where(Instrument.symbol == proposal.contract_symbol)).scalar_one_or_none()
    if inst is None or inst.lot_size is None or inst.lot_size <= 0:
        return {"executed": False, "status": "REJECTED", "reason": "INVALID_CONTRACT_OR_LOT_SIZE"}
    if proposal.quantity <= 0 or (proposal.quantity % inst.lot_size) != 0:
        return {"executed": False, "status": "REJECTED", "reason": "INVALID_WHOLE_LOT_QUANTITY"}

    # Causal linkage verification between ML decision, Risk proposal, and Instrument
    if (
        proposal.ml_model_uid != ml_log.model_uid
        or proposal.ml_policy_version != ml_log.policy_version
        or proposal.contract_symbol != inst.symbol
        or (ml_log.decision_timestamp is not None and proposal.decision_timestamp != ml_log.decision_timestamp)
    ):
        return {"executed": False, "status": "REJECTED", "reason": "PROPOSAL_ML_IDENTITY_MISMATCH"}

    decision_ts = ml_log.decision_timestamp or ml_log.as_of_timestamp
    idem_key = f"pexec:{account_uid}:{ml_log.id}:{proposal.proposal_uid}"
    ist_now = now.astimezone(IST)
    t_start = datetime.strptime(s.PAPER_ENTRY_START_IST, "%H:%M").time()
    t_cutoff = datetime.strptime(cfg.session_and_expiry.entry_cutoff_ist, "%H:%M").time()

    try:
        acc = _lock_paper_account(db, account_uid)
        _rollover_ist_windows(acc, now)

        if proposal.account_uid != acc.risk_account_uid:
            db.rollback()
            return {"executed": False, "status": "REJECTED", "reason": "PROPOSAL_ACCOUNT_MISMATCH"}

        # Check durable PaperSession authorization (date-bounded, expiry-bounded, non-revoked)
        sess = db.execute(
            select(PaperSession).where(PaperSession.account_uid == account_uid, PaperSession.session_date_ist == ist_now.date())
        ).scalar_one_or_none()
        if require_session_record and sess is None:
            db.rollback()
            return {"executed": False, "status": "REJECTED", "reason": "PAPER_SESSION_NOT_AUTHORIZED"}
        if sess is not None:
            if sess.revoked:
                db.rollback()
                return {"executed": False, "status": "REJECTED", "reason": "PAPER_SESSION_REVOKED"}
            if sess.expires_at is not None:
                exp_utc = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
                if now >= exp_utc:
                    db.rollback()
                    return {"executed": False, "status": "REJECTED", "reason": "PAPER_SESSION_EXPIRED"}
            if sess.status not in ("AUTHORIZED", "PRE_MARKET_READY", "OBSERVATION", "ACTIVE"):
                db.rollback()
                return {"executed": False, "status": "REJECTED", "reason": f"PAPER_SESSION_STATE_BLOCKS_ENTRY:{sess.status}"}

        # Block new entries if unresolved prior-session exposure or failed reconciliation exists
        prior_unresolved = db.execute(
            select(PaperPosition).where(
                PaperPosition.account_id == acc.id,
                PaperPosition.status.in_(("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT")),
            )
        ).scalars().all()
        for p_old in prior_unresolved:
            p_open_ist = (p_old.opened_at if p_old.opened_at.tzinfo else p_old.opened_at.replace(tzinfo=timezone.utc)).astimezone(IST).date()
            if p_open_ist < ist_now.date():
                if p_old.status != "UNRESOLVED_EXIT":
                    p_old.status = "UNRESOLVED_EXIT"
                    p_old.updated_at = now
                    db.commit()
                else:
                    db.rollback()
                return {"executed": False, "status": "REJECTED", "reason": "PRIOR_SESSION_UNRESOLVED_EXPOSURE_BLOCKED"}

        failed_recon = db.execute(
            select(PaperReconciliationReport)
            .where(
                PaperReconciliationReport.account_uid == account_uid,
                PaperReconciliationReport.status == "FAILED",
                PaperReconciliationReport.resolved.is_(False),
            )
            .limit(1)
        ).scalar_one_or_none()
        if failed_recon is not None:
            db.rollback()
            return {"executed": False, "status": "REJECTED", "reason": "UNRESOLVED_LEDGER_RECONCILIATION_FAILURE"}

        existing = db.execute(
            select(PaperOrder).where(PaperOrder.account_id == acc.id, PaperOrder.idempotency_key == idem_key)
        ).scalar_one_or_none()
        if existing is not None:
            db.rollback()
            return {"executed": False, "status": "DUPLICATE_REJECTED", "reason": "DUPLICATE_SIGNAL_OR_ORDER", "order_uid": existing.order_uid}

        # Session & expiry window gates
        if not is_nse_trading_day(ist_now.date()) or not (t_start <= ist_now.time() < t_cutoff):
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="OUTSIDE_PAPER_ENTRY_WINDOW_0945_1445_IST",
                decision_ts=decision_ts, now=now,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        if inst.expiry_date is None or inst.expiry_date < ist_now.date() or (
            not cfg.session_and_expiry.allow_expiry_day_trades and inst.expiry_date == ist_now.date()
        ):
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="CONTRACT_EXPIRED_OR_EXPIRY_DAY_BLOCKED",
                decision_ts=decision_ts, now=now,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        # Kill switch check
        ks = db.execute(select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == acc.risk_account_uid)).scalar_one_or_none()
        if ks is not None and ks.state != "ACTIVE":
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason=f"KILL_SWITCH_{ks.state}",
                decision_ts=decision_ts, now=now,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        # Account risk limits & consecutive-loss cooldown
        risk_acc = db.execute(
            select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == acc.risk_account_uid)
        ).scalar_one_or_none()
        if risk_acc is not None and risk_acc.cooldown_until is not None:
            cd_until = risk_acc.cooldown_until if risk_acc.cooldown_until.tzinfo else risk_acc.cooldown_until.replace(tzinfo=timezone.utc)
            if now < cd_until:
                ord_rej = _reject_audit_order(
                    db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                    ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                    contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                    lot_size=inst.lot_size, reason="CONSECUTIVE_LOSS_COOLDOWN_ACTIVE",
                    decision_ts=decision_ts, now=now,
                )
                return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        init_cap = _d(acc.initial_capital)
        if (
            acc.open_positions_count >= cfg.capital.max_open_positions
            or acc.daily_trades_count >= cfg.capital.max_trades_per_session
            or _d(acc.daily_realized_pnl) <= -(init_cap * _d(cfg.capital.max_daily_loss_pct))
            or _d(acc.weekly_realized_pnl) <= -(init_cap * _d(cfg.capital.max_weekly_loss_pct))
            or Decimal(str(acc.current_drawdown_pct)) >= Decimal(str(cfg.capital.max_portfolio_drawdown_pct))
        ):
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="RISK_PORTFOLIO_LIMIT_REACHED",
                decision_ts=decision_ts, now=now,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        # Fetch latest causal genuine FYERS OptionQuote (handles out-of-order & duplicate quotes)
        quote = db.execute(
            select(OptionQuote)
            .where(
                OptionQuote.instrument_id == inst.id,
                OptionQuote.data_source == "FYERS_LIVE_V3",
                OptionQuote.exchange_timestamp <= now,
                OptionQuote.available_at <= now,
            )
            .order_by(OptionQuote.exchange_timestamp.desc(), OptionQuote.local_sequence.desc().nullslast(), OptionQuote.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if quote is None:
            latest_any = db.execute(
                select(OptionQuote)
                .where(OptionQuote.instrument_id == inst.id, OptionQuote.data_source == "FYERS_LIVE_V3")
                .order_by(OptionQuote.exchange_timestamp.desc(), OptionQuote.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            rej_reason = "FUTURE_OPTION_QUOTE_REJECTED" if latest_any is not None else "MISSING_GENUINE_OPTION_QUOTE"
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason=rej_reason,
                decision_ts=decision_ts, now=now,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        qt = quote.exchange_timestamp if quote.exchange_timestamp.tzinfo else quote.exchange_timestamp.replace(tzinfo=timezone.utc)
        q_avail = quote.available_at if (quote.available_at and quote.available_at.tzinfo) else (quote.available_at.replace(tzinfo=timezone.utc) if quote.available_at else qt)
        if qt > now or q_avail > now:
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="FUTURE_OPTION_QUOTE_REJECTED",
                decision_ts=decision_ts, now=now, quote_ts=qt,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        if (now - qt).total_seconds() > freshness_limit or (now - q_avail).total_seconds() > freshness_limit:
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="STALE_OPTION_QUOTE_FOR_EXECUTION",
                decision_ts=decision_ts, now=now, quote_ts=qt, status_name="EXPIRED",
            )
            return {"executed": False, "status": "EXPIRED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        bid = float(quote.bid_price or 0.0)
        ask = float(quote.ask_price or 0.0)
        spread_pct = (ask - bid) / ask if ask > 0 else 1.0
        if (
            not math.isfinite(bid) or not math.isfinite(ask) or bid <= 0 or ask < bid
            or spread_pct > cfg.contract_filters.max_bid_ask_spread_pct
            or (quote.volume or 0) < cfg.contract_filters.min_contract_volume
            or (quote.open_interest or 0) < cfg.contract_filters.min_contract_oi
        ):
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="QUOTE_SPREAD_OR_LIQUIDITY_FAILED",
                decision_ts=decision_ts, now=now, quote_ts=qt,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        # Simulate side-aware BUY fill (ask + adverse slippage, conservative full-fill depth check)
        bt_cfg.execution.allow_partial_fills_only_with_liquidity_evidence = False
        fill_sim = simulate_side_aware_fill(
            side="BUY",
            requested_qty=proposal.quantity,
            lot_size=inst.lot_size,
            order_contract_symbol=inst.symbol,
            quote_contract_symbol=inst.symbol,
            expiry_date=inst.expiry_date,
            bid=bid,
            ask=ask,
            available_volume=int(quote.volume or 0),
            executable_depth=quote.ask_quantity,
            quote_timestamp=now,
            order_eligible_at=now,
            cfg=bt_cfg,
        )
        if not fill_sim.get("filled"):
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason=str(fill_sim.get("reason") or "FILL_REJECTED"),
                decision_ts=decision_ts, now=now, quote_ts=qt,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        fill_qty = int(fill_sim["fill_qty"])
        fill_price_d = _d(fill_sim["fill_price"])
        slippage_d = _d(fill_sim["slippage_inr"])
        cost_basis_d = (fill_price_d * Decimal(fill_qty)).quantize(QUANT, rounding=ROUND_HALF_UP)
        entry_charges_d = compute_entry_charges_inr(entry_price=float(fill_price_d), quantity=fill_qty, cfg=cfg)
        required_cash_d = cost_basis_d + entry_charges_d

        if _d(acc.available_cash) < required_cash_d:
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="INSUFFICIENT_AVAILABLE_CASH",
                decision_ts=decision_ts, now=now, quote_ts=qt,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        max_exposure = _d(acc.total_equity) * Decimal(str(cfg.capital.max_capital_exposure_pct))
        if (_d(acc.reserved_capital) + _d(acc.position_cost_basis) + cost_basis_d) > max_exposure:
            ord_rej = _reject_audit_order(
                db, acc=acc, idempotency_key=idem_key, proposal_uid=proposal.proposal_uid,
                ml_log_id=ml_log.id, source_episode_key=proposal.source_episode_key, instrument_id=inst.id,
                contract_symbol=inst.symbol, side="BUY", requested_qty=proposal.quantity,
                lot_size=inst.lot_size, reason="MAX_CAPITAL_EXPOSURE_EXCEEDED",
                decision_ts=decision_ts, now=now, quote_ts=qt,
            )
            return {"executed": False, "status": "REJECTED", "reason": ord_rej.rejection_reason, "order_uid": ord_rej.order_uid}

        # Atomic reservation -> fill -> position creation
        order = PaperOrder(
            account_id=acc.id,
            order_uid=f"pord_{uuid.uuid4().hex[:16]}",
            idempotency_key=idem_key,
            proposal_uid=proposal.proposal_uid,
            ml_decision_log_id=ml_log.id,
            source_episode_key=proposal.source_episode_key,
            instrument_id=inst.id,
            contract_symbol=inst.symbol,
            side="BUY",
            order_type="MARKET_PAPER_ENTRY",
            requested_qty=fill_qty,
            lot_size=inst.lot_size,
            reserved_amount_inr=required_cash_d,
            status="CREATED",
            decision_timestamp=decision_ts,
            eligible_at=now,
            quote_timestamp=qt,
            provenance_json={"quote_event_uid": quote.event_uid, "ml_model_uid": ml_log.model_uid, "raw_score": ml_log.raw_movement_score},
            paper_only=True,
            execution_authorized=False,
        )
        transition_paper_order(order, "RISK_APPROVED", now=now)
        transition_paper_order(order, "PENDING_FILL", now=now)
        transition_paper_order(order, "FILLED", now=now)
        db.add(order)
        db.flush()

        fill = PaperFill(
            account_id=acc.id,
            order_id=order.id,
            fill_uid=f"pfill_{uuid.uuid4().hex[:16]}",
            contract_symbol=inst.symbol,
            side="BUY",
            fill_qty=fill_qty,
            fill_price=fill_price_d,
            gross_value_inr=cost_basis_d,
            slippage_inr=slippage_d,
            charges_inr=entry_charges_d,
            quote_event_uid=quote.event_uid,
            quote_timestamp=qt,
            fill_timestamp=now,
        )
        db.add(fill)

        pos = PaperPosition(
            account_id=acc.id,
            position_uid=f"ppos_{uuid.uuid4().hex[:16]}",
            entry_order_id=order.id,
            instrument_id=inst.id,
            contract_symbol=inst.symbol,
            direction=ml_log.decision,
            status="OPEN",
            open_qty=fill_qty,
            lot_size=inst.lot_size,
            avg_entry_price=fill_price_d,
            cost_basis_inr=cost_basis_d,
            entry_charges_inr=entry_charges_d,
            stop_loss_price=_d(proposal.stop_loss_price),
            target_price=_d(proposal.target_price),
            last_mark_price=fill_price_d,
            unrealized_pnl_inr=Decimal("0.0000"),
            realized_pnl_inr=Decimal("0.0000"),
            opened_at=now,
            updated_at=now,
        )
        db.add(pos)
        db.flush()

        db.add(
            PaperPositionEvent(
                account_id=acc.id,
                position_id=pos.id,
                event_uid=f"pevt_{uuid.uuid4().hex[:16]}",
                event_type="OPENED",
                previous_status=None,
                new_status="OPEN",
                price=fill_price_d,
                details_json={"fill_uid": fill.fill_uid, "quote_event_uid": quote.event_uid, "entry_charges_inr": str(entry_charges_d)},
                event_timestamp=now,
            )
        )

        # Update account balances: deduct cost_basis + entry_charges from available_cash, add cost_basis to position_cost_basis
        acc.available_cash = _d(acc.available_cash) - required_cash_d
        acc.position_cost_basis = _d(acc.position_cost_basis) + cost_basis_d
        acc.total_charges_inr = _d(acc.total_charges_inr) + entry_charges_d
        acc.open_positions_count += 1
        acc.daily_trades_count += 1
        acc.updated_at = now
        _update_equity_and_drawdown(acc)
        assert_account_invariants(acc)
        sync_risk_capital_account(db, acc, as_of_utc=now)

        from app.services.notifications.paper_notifications import enqueue_paper_notification

        enqueue_paper_notification(
            db,
            account_uid=acc.account_uid,
            event_type="PAPER_ENTRY_FILLED",
            dedup_key=f"paper_entry:{order.order_uid}",
            payload={
                "account_uid": acc.account_uid,
                "contract_symbol": inst.symbol,
                "direction": ml_log.decision,
                "fill_qty": fill_qty,
                "fill_price": str(fill_price_d),
                "ml_raw_score": str(ml_log.raw_movement_score),
                "cost_basis_inr": str(cost_basis_d),
                "entry_charges_inr": str(entry_charges_d),
                "stop_loss_price": str(pos.stop_loss_price),
                "target_price": str(pos.target_price),
                "available_cash_after": str(acc.available_cash),
                "total_equity_after": str(acc.total_equity),
            },
            as_of_timestamp=now,
            settings=s,
            commit=False,
        )
        db.commit()
        return {
            "executed": True,
            "status": "FILLED",
            "order_uid": order.order_uid,
            "fill_uid": fill.fill_uid,
            "position_uid": pos.position_uid,
            "contract_symbol": inst.symbol,
            "direction": ml_log.decision,
            "fill_qty": fill_qty,
            "fill_price": str(fill_price_d),
            "cost_basis_inr": str(cost_basis_d),
            "slippage_inr": str(slippage_d),
            "entry_charges_inr": str(entry_charges_d),
            "available_cash_after": str(acc.available_cash),
            "total_equity_after": str(acc.total_equity),
            "paper_only": True,
            "execution_authorized": False,
        }
    except Exception:
        db.rollback()
        raise
