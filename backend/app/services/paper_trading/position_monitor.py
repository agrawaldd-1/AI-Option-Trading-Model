from __future__ import annotations

import hmac
import math
import uuid
from datetime import datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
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
    PaperTrade,
)
from app.models.risk import RiskCapitalAccount, RiskKillSwitchEvent, RiskKillSwitchState
from app.services.backtesting.configuration import load_backtesting_config
from app.services.backtesting.fill_engine import simulate_side_aware_fill
from app.services.paper_trading.execution import transition_paper_order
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
MARKET_CLOSE_IST = time(15, 30)

EXIT_TRIGGER_PRIORITY: tuple[str, ...] = (
    "KILL_SWITCH_EXIT",
    "MANDATORY_SQUARE_OFF",
    "STOP_LOSS_EXIT",
    "TARGET_EXIT",
    "MAX_HOLDING_TIME_EXIT",
    "MANUAL_EXIT",
)

ACTIVE_POSITION_STATUSES: tuple[str, ...] = ("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT")


def compute_exit_charges_inr(*, exit_price: float, quantity: int, cfg: RiskConfig) -> Decimal:
    """Compute exit-side statutory & brokerage charges (STT is sell-side; stamp duty is buy-side only)."""
    if quantity <= 0 or exit_price <= 0:
        return Decimal("0.0000")
    tc = cfg.transaction_costs
    sell_turnover = float(exit_price) * int(quantity)
    brokerage = tc.brokerage_per_order_inr
    stt = sell_turnover * tc.stt_sell_pct
    exchange_txn = sell_turnover * tc.exchange_txn_pct
    sebi = sell_turnover * tc.sebi_turnover_pct
    gst = (brokerage + exchange_txn + sebi) * tc.gst_on_charges_pct
    return _d(brokerage + stt + exchange_txn + sebi + gst)


def _lock_position(db: Session, position_uid: str, *, lock_timeout_ms: int = 5000) -> PaperPosition | None:
    q = select(PaperPosition).where(PaperPosition.position_uid == position_uid)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text(f"SET LOCAL lock_timeout = '{int(lock_timeout_ms)}ms'"))
        q = q.with_for_update()
    return db.execute(q).scalar_one_or_none()


def _latest_causal_fyers_quote(
    db: Session,
    *,
    instrument_id: int,
    now: datetime,
) -> OptionQuote | None:
    """
    Fetch the latest genuine FYERS_LIVE_V3 OptionQuote whose exchange_timestamp and
    available_at are both <= now (never peeks into future quotes, handles out-of-order
    arrival via exchange_timestamp, local_sequence, id ordering).
    """
    return db.execute(
        select(OptionQuote)
        .where(
            OptionQuote.instrument_id == instrument_id,
            OptionQuote.data_source == "FYERS_LIVE_V3",
            OptionQuote.exchange_timestamp <= now,
            OptionQuote.available_at <= now,
        )
        .order_by(
            OptionQuote.exchange_timestamp.desc(),
            OptionQuote.local_sequence.desc().nullslast(),
            OptionQuote.id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()


def _validate_exit_quote(
    db: Session,
    *,
    instrument_id: int,
    now: datetime,
    freshness_limit: float,
) -> tuple[OptionQuote | None, str | None]:
    """Validate genuine FYERS exit quote presence, causality, freshness, and valid bid."""
    latest_any = db.execute(
        select(OptionQuote)
        .where(OptionQuote.instrument_id == instrument_id, OptionQuote.data_source == "FYERS_LIVE_V3")
        .order_by(OptionQuote.exchange_timestamp.desc(), OptionQuote.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if latest_any is None:
        return None, "MISSING_GENUINE_EXIT_QUOTE"

    lt_ex = latest_any.exchange_timestamp if latest_any.exchange_timestamp.tzinfo else latest_any.exchange_timestamp.replace(tzinfo=timezone.utc)
    lt_av = latest_any.available_at if (latest_any.available_at and latest_any.available_at.tzinfo) else (
        latest_any.available_at.replace(tzinfo=timezone.utc) if latest_any.available_at else lt_ex
    )
    if lt_ex > now or lt_av > now:
        # Check if an earlier causal quote exists before rejecting as future-only
        causal_q = _latest_causal_fyers_quote(db, instrument_id=instrument_id, now=now)
        if causal_q is None:
            return None, "FUTURE_EXIT_QUOTE_REJECTED"
        quote = causal_q
    else:
        quote = latest_any

    qt = quote.exchange_timestamp if quote.exchange_timestamp.tzinfo else quote.exchange_timestamp.replace(tzinfo=timezone.utc)
    q_avail = quote.available_at if (quote.available_at and quote.available_at.tzinfo) else (
        quote.available_at.replace(tzinfo=timezone.utc) if quote.available_at else qt
    )
    if (now - qt).total_seconds() > freshness_limit or (now - q_avail).total_seconds() > freshness_limit:
        return quote, "STALE_EXIT_QUOTE"

    bid = float(quote.bid_price or 0.0)
    ask = float(quote.ask_price or 0.0)
    if not math.isfinite(bid) or bid <= 0 or (ask > 0 and ask < bid):
        return quote, "INVALID_EXIT_BID_QUOTE"

    return quote, None


def _record_pending_or_unresolved_exit(
    db: Session,
    *,
    acc: PaperAccount,
    pos: PaperPosition,
    reason: str,
    event_type: str,
    new_status: str,
    now: datetime,
    details: dict[str, Any] | None = None,
) -> None:
    prev_status = pos.status
    if pos.status != new_status:
        pos.status = new_status
    pos.updated_at = now
    db.add(
        PaperPositionEvent(
            account_id=acc.id,
            position_id=pos.id,
            event_uid=f"pevt_{uuid.uuid4().hex[:16]}",
            event_type=event_type,
            previous_status=prev_status,
            new_status=new_status,
            price=pos.last_mark_price,
            details_json={"reason": reason, **(details or {})},
            event_timestamp=now,
        )
    )


def _auto_halt_kill_switch_if_breached(
    db: Session,
    *,
    acc: PaperAccount,
    cfg: RiskConfig,
    now: datetime,
    settings: Settings | None = None,
) -> None:
    from app.services.notifications.paper_notifications import enqueue_paper_notification

    init_cap = _d(acc.initial_capital)
    daily_breach = cfg.kill_switch.auto_halt_on_daily_loss and (
        _d(acc.daily_realized_pnl) <= -(init_cap * _d(cfg.capital.max_daily_loss_pct))
    )
    weekly_breach = _d(acc.weekly_realized_pnl) <= -(init_cap * _d(cfg.capital.max_weekly_loss_pct))
    dd_breach = cfg.kill_switch.auto_halt_on_drawdown and (
        Decimal(str(acc.current_drawdown_pct)) >= Decimal(str(cfg.capital.max_portfolio_drawdown_pct))
    )
    sess_date_str = now.astimezone(IST).date().isoformat()
    iso_week = now.astimezone(IST).date().isocalendar()
    week_key = f"{iso_week.year}-W{iso_week.week:02d}"

    if daily_breach:
        enqueue_paper_notification(
            db,
            account_uid=acc.account_uid,
            event_type="PAPER_DAILY_LOSS_LIMIT",
            dedup_key=f"paper_risk_daily:{acc.account_uid}:{sess_date_str}",
            payload={
                "account_uid": acc.account_uid,
                "daily_realized_pnl": str(acc.daily_realized_pnl),
                "limit_pct": str(cfg.capital.max_daily_loss_pct),
            },
            as_of_timestamp=now,
            settings=settings,
            commit=False,
        )
    if weekly_breach:
        enqueue_paper_notification(
            db,
            account_uid=acc.account_uid,
            event_type="PAPER_WEEKLY_LOSS_LIMIT",
            dedup_key=f"paper_risk_weekly:{acc.account_uid}:{week_key}",
            payload={
                "account_uid": acc.account_uid,
                "weekly_realized_pnl": str(acc.weekly_realized_pnl),
                "limit_pct": str(cfg.capital.max_weekly_loss_pct),
            },
            as_of_timestamp=now,
            settings=settings,
            commit=False,
        )
    if dd_breach:
        enqueue_paper_notification(
            db,
            account_uid=acc.account_uid,
            event_type="PAPER_MAX_DRAWDOWN",
            dedup_key=f"paper_risk_dd:{acc.account_uid}:{sess_date_str}",
            payload={
                "account_uid": acc.account_uid,
                "current_drawdown_pct": str(acc.current_drawdown_pct),
                "limit_pct": str(cfg.capital.max_portfolio_drawdown_pct),
            },
            as_of_timestamp=now,
            settings=settings,
            commit=False,
        )

    if not (daily_breach or dd_breach):
        return

    reason = "AUTO_HALT_DAILY_LOSS" if daily_breach else "AUTO_HALT_DRAWDOWN"
    ks = db.execute(select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == acc.risk_account_uid)).scalar_one_or_none()
    prev_state = ks.state if ks is not None else "ACTIVE"
    if prev_state == "HALTED":
        return
    if ks is None:
        ks = RiskKillSwitchState(
            account_uid=acc.risk_account_uid,
            state="HALTED",
            reason=reason,
            updated_by="PAPER_MONITOR",
            updated_at=now,
        )
        db.add(ks)
    else:
        ks.state = "HALTED"
        ks.reason = reason
        ks.updated_by = "PAPER_MONITOR"
        ks.updated_at = now
    db.add(
        RiskKillSwitchEvent(
            account_uid=acc.risk_account_uid,
            previous_state=prev_state,
            new_state="HALTED",
            action="AUTO_HALT",
            reason=reason,
            authorized_by="PAPER_MONITOR",
            created_at=now,
        )
    )
    enqueue_paper_notification(
        db,
        account_uid=acc.account_uid,
        event_type="PAPER_KILL_SWITCH_HALT",
        dedup_key=f"paper_ks_halt:{acc.account_uid}:{reason}:{sess_date_str}",
        payload={"account_uid": acc.account_uid, "reason": reason, "daily_pnl": str(acc.daily_realized_pnl)},
        as_of_timestamp=now,
        settings=settings,
        commit=False,
    )


def execute_paper_exit(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    position_uid: str,
    exit_reason: str,
    as_of_timestamp: datetime | None = None,
    execution_freshness_max_seconds: float | None = None,
    feed_connected: bool = True,
    risk_cfg: RiskConfig | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Atomically exit an open/pending paper position using a genuine FYERS_LIVE_V3
    executable bid quote (never LTP, candle close, or theoretical price).
    """
    s = settings or get_settings()
    auth_ok, auth_err = check_paper_authorization(s)
    if not auth_ok:
        return {"exited": False, "status": "REJECTED", "reason": auth_err}

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    freshness_limit = (
        float(execution_freshness_max_seconds)
        if execution_freshness_max_seconds is not None
        else float(s.PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS)
    )
    cfg, _ = (risk_cfg, "") if risk_cfg is not None else load_risk_config()
    bt_cfg, _ = load_backtesting_config()
    ist_now = now.astimezone(IST)

    try:
        acc = _lock_paper_account(db, account_uid)
        _rollover_ist_windows(acc, now)
        pos = _lock_position(db, position_uid)
        if pos is None or pos.account_id != acc.id:
            db.rollback()
            return {"exited": False, "status": "REJECTED", "reason": "POSITION_NOT_FOUND"}
        if pos.status == "CLOSED" or pos.open_qty <= 0:
            db.rollback()
            return {"exited": False, "status": "DUPLICATE_EXIT_REJECTED", "reason": "POSITION_ALREADY_CLOSED", "position_uid": pos.position_uid}

        idem_key = f"pexit:{account_uid}:{pos.position_uid}"
        existing_exit_ord = db.execute(
            select(PaperOrder).where(PaperOrder.account_id == acc.id, PaperOrder.idempotency_key == idem_key)
        ).scalar_one_or_none()
        if existing_exit_ord is not None and existing_exit_ord.status == "FILLED":
            db.rollback()
            return {"exited": False, "status": "DUPLICATE_EXIT_REJECTED", "reason": "DUPLICATE_EXIT_ORDER", "order_uid": existing_exit_ord.order_uid}

        if not feed_connected:
            _record_pending_or_unresolved_exit(
                db, acc=acc, pos=pos, reason="FEED_DISCONNECTED",
                event_type="EXIT_DEFERRED_FEED_DISCONNECT", new_status="PENDING_EXIT",
                now=now, details={"exit_reason": exit_reason},
            )
            db.commit()
            return {"exited": False, "status": "PENDING_EXIT", "reason": "FEED_DISCONNECTED", "position_uid": pos.position_uid}

        if not is_nse_trading_day(ist_now.date()) or ist_now.time() >= MARKET_CLOSE_IST:
            _record_pending_or_unresolved_exit(
                db, acc=acc, pos=pos, reason="UNRESOLVED_MARKET_CLOSED",
                event_type="UNRESOLVED_EXPOSURE", new_status="UNRESOLVED_EXIT",
                now=now, details={"exit_reason": exit_reason},
            )
            from app.services.notifications.paper_notifications import enqueue_paper_notification

            enqueue_paper_notification(
                db,
                account_uid=acc.account_uid,
                event_type="PAPER_UNRESOLVED_EXPOSURE",
                dedup_key=f"paper_unres:{pos.position_uid}:{ist_now.date().isoformat()}",
                payload={"account_uid": acc.account_uid, "contract_symbol": pos.contract_symbol, "open_qty": pos.open_qty, "reason": "UNRESOLVED_MARKET_CLOSED"},
                as_of_timestamp=now,
                settings=s,
                commit=False,
            )
            db.commit()
            return {"exited": False, "status": "UNRESOLVED_EXIT", "reason": "UNRESOLVED_MARKET_CLOSED", "position_uid": pos.position_uid}

        inst = db.execute(select(Instrument).where(Instrument.id == pos.instrument_id)).scalar_one_or_none()
        if inst is None or inst.lot_size is None or inst.lot_size <= 0:
            _record_pending_or_unresolved_exit(
                db, acc=acc, pos=pos, reason="INVALID_CONTRACT_OR_LOT_SIZE",
                event_type="EXIT_DEFERRED", new_status="PENDING_EXIT", now=now,
            )
            db.commit()
            return {"exited": False, "status": "PENDING_EXIT", "reason": "INVALID_CONTRACT_OR_LOT_SIZE", "position_uid": pos.position_uid}

        quote, q_err = _validate_exit_quote(db, instrument_id=inst.id, now=now, freshness_limit=freshness_limit)
        if q_err is not None or quote is None:
            _record_pending_or_unresolved_exit(
                db, acc=acc, pos=pos, reason=q_err or "MISSING_GENUINE_EXIT_QUOTE",
                event_type="EXIT_DEFERRED", new_status="PENDING_EXIT",
                now=now, details={"requested_exit_reason": exit_reason},
            )
            db.commit()
            return {"exited": False, "status": "PENDING_EXIT", "reason": q_err or "MISSING_GENUINE_EXIT_QUOTE", "position_uid": pos.position_uid}

        bid = float(quote.bid_price)
        ask = float(quote.ask_price or bid)
        bt_cfg.execution.allow_partial_fills_only_with_liquidity_evidence = False
        fill_sim = simulate_side_aware_fill(
            side="SELL",
            requested_qty=pos.open_qty,
            lot_size=inst.lot_size,
            order_contract_symbol=inst.symbol,
            quote_contract_symbol=inst.symbol,
            expiry_date=inst.expiry_date,
            bid=bid,
            ask=ask,
            available_volume=int(quote.volume or 0),
            executable_depth=quote.bid_quantity,
            quote_timestamp=now,
            order_eligible_at=now,
            cfg=bt_cfg,
        )
        if not fill_sim.get("filled"):
            reason = str(fill_sim.get("reason") or "INSUFFICIENT_BID_DEPTH")
            _record_pending_or_unresolved_exit(
                db, acc=acc, pos=pos, reason=reason,
                event_type="EXIT_DEFERRED", new_status="PENDING_EXIT",
                now=now, details={"requested_exit_reason": exit_reason},
            )
            db.commit()
            return {"exited": False, "status": "PENDING_EXIT", "reason": reason, "position_uid": pos.position_uid}

        qt = quote.exchange_timestamp if quote.exchange_timestamp.tzinfo else quote.exchange_timestamp.replace(tzinfo=timezone.utc)
        fill_qty = int(fill_sim["fill_qty"])
        fill_price_d = _d(fill_sim["fill_price"])
        slippage_d = _d(fill_sim["slippage_inr"])
        exit_proceeds_d = (fill_price_d * Decimal(fill_qty)).quantize(QUANT, rounding=ROUND_HALF_UP)
        exit_charges_d = compute_exit_charges_inr(exit_price=float(fill_price_d), quantity=fill_qty, cfg=cfg)

        entry_ord = db.execute(select(PaperOrder).where(PaperOrder.id == pos.entry_order_id)).scalar_one_or_none()
        entry_fill = db.execute(select(PaperFill).where(PaperFill.order_id == pos.entry_order_id)).scalar_one_or_none()
        ml_log = (
            db.execute(select(MLResearchDecisionLog).where(MLResearchDecisionLog.id == entry_ord.ml_decision_log_id)).scalar_one_or_none()
            if entry_ord and entry_ord.ml_decision_log_id
            else None
        )

        exit_order = PaperOrder(
            account_id=acc.id,
            order_uid=f"pord_{uuid.uuid4().hex[:16]}",
            idempotency_key=idem_key,
            proposal_uid=entry_ord.proposal_uid if entry_ord else None,
            ml_decision_log_id=entry_ord.ml_decision_log_id if entry_ord else None,
            source_episode_key=pos.source_episode_key or (entry_ord.source_episode_key if entry_ord else None),
            instrument_id=inst.id,
            contract_symbol=inst.symbol,
            side="SELL",
            order_type="MARKET_PAPER_EXIT",
            requested_qty=fill_qty,
            lot_size=inst.lot_size,
            reserved_amount_inr=Decimal("0.0000"),
            status="CREATED",
            decision_timestamp=now,
            eligible_at=now,
            quote_timestamp=qt,
            provenance_json={"exit_reason": exit_reason, "quote_event_uid": quote.event_uid, "position_uid": pos.position_uid},
            paper_only=True,
            execution_authorized=False,
        )
        transition_paper_order(exit_order, "RISK_APPROVED", now=now)
        transition_paper_order(exit_order, "PENDING_FILL", now=now)
        transition_paper_order(exit_order, "FILLED", now=now)
        db.add(exit_order)
        db.flush()

        exit_fill = PaperFill(
            account_id=acc.id,
            order_id=exit_order.id,
            fill_uid=f"pfill_{uuid.uuid4().hex[:16]}",
            contract_symbol=inst.symbol,
            side="SELL",
            fill_qty=fill_qty,
            fill_price=fill_price_d,
            gross_value_inr=exit_proceeds_d,
            slippage_inr=slippage_d,
            charges_inr=exit_charges_d,
            quote_event_uid=quote.event_uid,
            quote_timestamp=qt,
            fill_timestamp=now,
        )
        db.add(exit_fill)

        gross_pnl_d = exit_proceeds_d - _d(pos.cost_basis_inr)
        total_trade_charges_d = _d(pos.entry_charges_inr) + exit_charges_d
        net_pnl_d = gross_pnl_d - total_trade_charges_d

        prev_pos_status = pos.status
        pos.status = "CLOSED"
        pos.open_qty = 0
        pos.last_mark_price = fill_price_d
        pos.unrealized_pnl_inr = Decimal("0.0000")
        pos.realized_pnl_inr = net_pnl_d
        pos.closed_at = now
        pos.updated_at = now

        trade = PaperTrade(
            account_id=acc.id,
            position_id=pos.id,
            trade_uid=f"ptrd_{uuid.uuid4().hex[:16]}",
            contract_symbol=inst.symbol,
            direction=pos.direction,
            qty=fill_qty,
            entry_price=_d(pos.avg_entry_price),
            exit_price=fill_price_d,
            gross_pnl_inr=gross_pnl_d,
            total_charges_inr=total_trade_charges_d,
            net_pnl_inr=net_pnl_d,
            exit_reason=exit_reason,
            strategy_name=(ml_log.strategy_name if ml_log and ml_log.strategy_name else "unknown"),
            source_episode_key=pos.source_episode_key or (entry_ord.source_episode_key if entry_ord else None),
            ml_model_uid=(ml_log.model_uid if ml_log else cfg.frozen_ml_pin.model_uid),
            ml_raw_score=(ml_log.raw_movement_score if ml_log else None),
            proposal_uid=entry_ord.proposal_uid if entry_ord else None,
            entry_quote_uid=entry_fill.quote_event_uid if entry_fill else None,
            exit_quote_uid=quote.event_uid,
            opened_at=pos.opened_at,
            closed_at=now,
            session_date_ist=ist_now.date(),
        )
        db.add(trade)
        db.add(
            PaperPositionEvent(
                account_id=acc.id,
                position_id=pos.id,
                event_uid=f"pevt_{uuid.uuid4().hex[:16]}",
                event_type="CLOSED",
                previous_status=prev_pos_status,
                new_status="CLOSED",
                price=fill_price_d,
                details_json={
                    "exit_reason": exit_reason,
                    "exit_order_uid": exit_order.order_uid,
                    "exit_fill_uid": exit_fill.fill_uid,
                    "gross_pnl_inr": str(gross_pnl_d),
                    "exit_charges_inr": str(exit_charges_d),
                    "net_pnl_inr": str(net_pnl_d),
                },
                event_timestamp=now,
            )
        )

        # Update PaperAccount balances atomically
        acc.available_cash = _d(acc.available_cash) + exit_proceeds_d - exit_charges_d
        acc.position_cost_basis = _d(acc.position_cost_basis) - _d(pos.cost_basis_inr)
        acc.realized_pnl = _d(acc.realized_pnl) + gross_pnl_d
        acc.total_charges_inr = _d(acc.total_charges_inr) + exit_charges_d
        acc.daily_realized_pnl = _d(acc.daily_realized_pnl) + net_pnl_d
        acc.weekly_realized_pnl = _d(acc.weekly_realized_pnl) + net_pnl_d
        acc.open_positions_count = max(0, int(acc.open_positions_count) - 1)

        remaining_open = list(
            db.execute(
                select(PaperPosition).where(
                    PaperPosition.account_id == acc.id,
                    PaperPosition.id != pos.id,
                    PaperPosition.status.in_(ACTIVE_POSITION_STATUSES),
                )
            ).scalars().all()
        )
        acc.unrealized_pnl = sum((_d(p.unrealized_pnl_inr) for p in remaining_open), Decimal("0.0000"))
        acc.updated_at = now
        _update_equity_and_drawdown(acc)
        assert_account_invariants(acc)
        sync_risk_capital_account(db, acc, as_of_utc=now)

        # Update consecutive-loss cooldown & auto kill-switch
        risk_acc = db.execute(select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == acc.risk_account_uid)).scalar_one_or_none()
        if risk_acc is not None:
            if net_pnl_d < Decimal("0.0000"):
                risk_acc.consecutive_losses = int(risk_acc.consecutive_losses or 0) + 1
                if risk_acc.consecutive_losses >= cfg.cooldown.max_consecutive_losses:
                    from datetime import timedelta

                    risk_acc.cooldown_until = now + timedelta(minutes=cfg.cooldown.cooldown_minutes)
            elif net_pnl_d > Decimal("0.0000"):
                risk_acc.consecutive_losses = 0
                risk_acc.cooldown_until = None
        _auto_halt_kill_switch_if_breached(db, acc=acc, cfg=cfg, now=now, settings=s)

        from app.services.notifications.paper_notifications import enqueue_paper_notification

        enqueue_paper_notification(
            db,
            account_uid=acc.account_uid,
            event_type="PAPER_EXIT_FILLED",
            dedup_key=f"paper_exit:{trade.trade_uid}",
            payload={
                "account_uid": acc.account_uid,
                "contract_symbol": inst.symbol,
                "exit_reason": exit_reason,
                "fill_qty": fill_qty,
                "fill_price": str(fill_price_d),
                "entry_charges_inr": str(total_trade_charges_d - exit_charges_d),
                "exit_charges_inr": str(exit_charges_d),
                "total_trade_charges_inr": str(total_trade_charges_d),
                "gross_pnl_inr": str(gross_pnl_d),
                "net_pnl_inr": str(net_pnl_d),
                "available_cash_after": str(acc.available_cash),
                "total_equity_after": str(acc.total_equity),
            },
            as_of_timestamp=now,
            settings=s,
            commit=False,
        )
        db.commit()
        return {
            "exited": True,
            "status": "CLOSED",
            "exit_reason": exit_reason,
            "position_uid": pos.position_uid,
            "order_uid": exit_order.order_uid,
            "fill_uid": exit_fill.fill_uid,
            "trade_uid": trade.trade_uid,
            "fill_qty": fill_qty,
            "fill_price": str(fill_price_d),
            "gross_proceeds_inr": str(exit_proceeds_d),
            "slippage_inr": str(slippage_d),
            "exit_charges_inr": str(exit_charges_d),
            "gross_pnl_inr": str(gross_pnl_d),
            "total_trade_charges_inr": str(total_trade_charges_d),
            "net_pnl_inr": str(net_pnl_d),
            "available_cash_after": str(acc.available_cash),
            "total_equity_after": str(acc.total_equity),
            "paper_only": True,
            "execution_authorized": False,
        }
    except Exception:
        db.rollback()
        raise


def execute_manual_paper_exit(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    position_uid: str,
    authorized_by: str,
    operator_api_key: str,
    as_of_timestamp: datetime | None = None,
    execution_freshness_max_seconds: float | None = None,
    feed_connected: bool = True,
    risk_cfg: RiskConfig | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Internal authenticated manual exit for an open paper position."""
    s = settings or get_settings()
    if (
        not authorized_by
        or not authorized_by.strip()
        or not operator_api_key
        or len(s.RISK_OPERATOR_API_KEY) < 8
        or not hmac.compare_digest(operator_api_key, s.RISK_OPERATOR_API_KEY)
    ):
        return {"exited": False, "status": "REJECTED", "reason": "MANUAL_EXIT_AUTHORIZATION_REQUIRED"}
    return execute_paper_exit(
        db,
        account_uid=account_uid,
        position_uid=position_uid,
        exit_reason="MANUAL_EXIT",
        as_of_timestamp=as_of_timestamp,
        execution_freshness_max_seconds=execution_freshness_max_seconds,
        feed_connected=feed_connected,
        risk_cfg=risk_cfg,
        settings=settings,
    )


def _evaluate_exit_trigger(
    *,
    bid_d: Decimal,
    pos: PaperPosition,
    now: datetime,
    kill_switch_active: bool,
    cfg: RiskConfig,
) -> str | None:
    """Evaluate exit triggers in strict deterministic priority order."""
    if kill_switch_active:
        return "KILL_SWITCH_EXIT"
    t_sqoff = datetime.strptime(cfg.session_and_expiry.mandatory_square_off_ist, "%H:%M").time()
    if now.astimezone(IST).time() >= t_sqoff:
        return "MANDATORY_SQUARE_OFF"
    if bid_d <= _d(pos.stop_loss_price):
        return "STOP_LOSS_EXIT"
    if bid_d >= _d(pos.target_price):
        return "TARGET_EXIT"
    opened = pos.opened_at if pos.opened_at.tzinfo else pos.opened_at.replace(tzinfo=timezone.utc)
    if (now - opened).total_seconds() >= (cfg.stop_loss.max_holding_minutes * 60):
        return "MAX_HOLDING_TIME_EXIT"
    return None


def monitor_open_positions(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    as_of_timestamp: datetime | None = None,
    execution_freshness_max_seconds: float | None = None,
    feed_connected: bool = True,
    risk_cfg: RiskConfig | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Continuously monitor open/pending paper positions independently of the 5m entry cycle.
    Performs conservative bid-based MTM, detects stale/disconnected feeds, and executes
    deterministic exits when triggered.
    """
    s = settings or get_settings()
    auth_ok, auth_err = check_paper_authorization(s)
    if not auth_ok:
        return {"monitored": False, "reason": auth_err, "positions": []}

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    freshness_limit = (
        float(execution_freshness_max_seconds)
        if execution_freshness_max_seconds is not None
        else float(s.PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS)
    )
    cfg, _ = (risk_cfg, "") if risk_cfg is not None else load_risk_config()

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        return {"monitored": False, "reason": "ACCOUNT_NOT_FOUND", "positions": []}

    positions = list(
        db.execute(
            select(PaperPosition)
            .where(PaperPosition.account_id == acc.id, PaperPosition.status.in_(ACTIVE_POSITION_STATUSES))
            .order_by(PaperPosition.id.asc())
        ).scalars().all()
    )
    ks = db.execute(select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == acc.risk_account_uid)).scalar_one_or_none()
    ks_halted = ks is not None and ks.state != "ACTIVE"

    results: list[dict[str, Any]] = []
    stale_count = 0
    exited_count = 0

    for pos in positions:
        if not feed_connected:
            stale_count += 1
            results.append({"position_uid": pos.position_uid, "valuation_status": "FEED_DISCONNECTED", "action": "ENTRY_BLOCKED_HOLD_EXPOSURE"})
            continue

        quote, q_err = _validate_exit_quote(db, instrument_id=pos.instrument_id or 0, now=now, freshness_limit=freshness_limit)
        if q_err is not None or quote is None:
            stale_count += 1
            if pos.status == "PENDING_EXIT" and now.astimezone(IST).time() >= MARKET_CLOSE_IST:
                _record_pending_or_unresolved_exit(
                    db, acc=acc, pos=pos, reason=q_err or "UNRESOLVED_MISSING_EXIT_QUOTE",
                    event_type="UNRESOLVED_EXPOSURE", new_status="UNRESOLVED_EXIT", now=now,
                )
                db.commit()
            results.append({"position_uid": pos.position_uid, "valuation_status": q_err, "action": "NO_FABRICATED_FILL"})
            continue

        bid_d = _d(quote.bid_price)
        pos.last_mark_price = bid_d
        pos.unrealized_pnl_inr = ((bid_d - _d(pos.avg_entry_price)) * Decimal(pos.open_qty)).quantize(QUANT, rounding=ROUND_HALF_UP)
        pos.updated_at = now
        db.commit()

        trigger = "PENDING_EXIT_RETRY" if pos.status == "PENDING_EXIT" else _evaluate_exit_trigger(
            bid_d=bid_d, pos=pos, now=now, kill_switch_active=ks_halted, cfg=cfg
        )
        if trigger is not None:
            reason = trigger if trigger != "PENDING_EXIT_RETRY" else (
                _evaluate_exit_trigger(bid_d=bid_d, pos=pos, now=now, kill_switch_active=ks_halted, cfg=cfg) or "PENDING_EXIT_RETRY"
            )
            exit_res = execute_paper_exit(
                db,
                account_uid=account_uid,
                position_uid=pos.position_uid,
                exit_reason=reason,
                as_of_timestamp=now,
                execution_freshness_max_seconds=freshness_limit,
                feed_connected=feed_connected,
                risk_cfg=cfg,
                settings=s,
            )
            if exit_res.get("exited"):
                exited_count += 1
            results.append({"position_uid": pos.position_uid, "valuation_status": "FRESH_BID_MTM", "trigger": reason, "exit_result": exit_res})
        else:
            results.append({"position_uid": pos.position_uid, "valuation_status": "FRESH_BID_MTM", "mark_price": str(bid_d), "unrealized_pnl_inr": str(pos.unrealized_pnl_inr)})

    # Recompute account unrealized P&L & equity atomically
    acc_locked = _lock_paper_account(db, account_uid)
    remaining_open = list(
        db.execute(
            select(PaperPosition).where(PaperPosition.account_id == acc_locked.id, PaperPosition.status.in_(ACTIVE_POSITION_STATUSES))
        ).scalars().all()
    )
    acc_locked.unrealized_pnl = sum((_d(p.unrealized_pnl_inr) for p in remaining_open), Decimal("0.0000"))
    acc_locked.updated_at = now
    _update_equity_and_drawdown(acc_locked)
    assert_account_invariants(acc_locked)
    sync_risk_capital_account(db, acc_locked, as_of_utc=now)

    from app.models.paper_trading import PaperNotificationOutbox
    from app.services.notifications.paper_notifications import enqueue_paper_notification

    sess_date_str = now.astimezone(IST).date().isoformat()
    degraded_reason = "FEED_DISCONNECTED" if not feed_connected else ("STALE_OR_MISSING_QUOTES" if stale_count > 0 else None)
    if degraded_reason is not None:
        enqueue_paper_notification(
            db,
            account_uid=account_uid,
            event_type="PAPER_STALE_FEED_OR_DISCONNECT",
            dedup_key=f"paper_feed_degraded:{account_uid}:{sess_date_str}:{degraded_reason}",
            payload={"account_uid": account_uid, "reason": degraded_reason, "stale_positions": stale_count},
            as_of_timestamp=now,
            settings=s,
            commit=False,
        )
    else:
        prior_degraded = db.execute(
            select(PaperNotificationOutbox.id).where(
                PaperNotificationOutbox.account_uid == account_uid,
                PaperNotificationOutbox.event_type == "PAPER_STALE_FEED_OR_DISCONNECT",
                PaperNotificationOutbox.dedup_key.like(f"paper_feed_degraded:{account_uid}:{sess_date_str}:%"),
            ).limit(1)
        ).scalar_one_or_none()
        if prior_degraded is not None:
            enqueue_paper_notification(
                db,
                account_uid=account_uid,
                event_type="PAPER_FEED_RECOVERED",
                dedup_key=f"paper_feed_recovered:{account_uid}:{sess_date_str}",
                payload={"account_uid": account_uid, "feed_status": "LIVE"},
                as_of_timestamp=now,
                settings=s,
                commit=False,
            )

    db.commit()

    return {
        "monitored": True,
        "feed_status": "DISCONNECTED" if not feed_connected else ("STALE" if stale_count > 0 else "LIVE"),
        "entry_blocked": (not feed_connected) or (stale_count > 0) or ks_halted,
        "open_positions_remaining": len(remaining_open),
        "exited_count": exited_count,
        "stale_count": stale_count,
        "positions": results,
    }


def run_mandatory_square_off(
    db: Session,
    *,
    account_uid: str = "PAPER_DEFAULT",
    as_of_timestamp: datetime | None = None,
    max_retries_per_position: int = 3,
    execution_freshness_max_seconds: float | None = None,
    feed_connected: bool = True,
    risk_cfg: RiskConfig | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Execute mandatory 15:15 IST square-off across all active paper positions with
    bounded retry behavior. Never fabricates fills when quotes are missing/stale.
    """
    s = settings or get_settings()
    auth_ok, auth_err = check_paper_authorization(s)
    if not auth_ok:
        return {"completed": False, "reason": auth_err}

    now = as_of_timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cfg, _ = (risk_cfg, "") if risk_cfg is not None else load_risk_config()
    t_sqoff = datetime.strptime(cfg.session_and_expiry.mandatory_square_off_ist, "%H:%M").time()
    ist_now = now.astimezone(IST)
    if ist_now.time() < t_sqoff:
        return {"completed": False, "reason": "BEFORE_MANDATORY_SQUARE_OFF_1515_IST"}

    acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == account_uid)).scalar_one_or_none()
    if acc is None:
        return {"completed": False, "reason": "ACCOUNT_NOT_FOUND"}

    active_positions = list(
        db.execute(
            select(PaperPosition)
            .where(PaperPosition.account_id == acc.id, PaperPosition.status.in_(ACTIVE_POSITION_STATUSES))
            .order_by(PaperPosition.id.asc())
        ).scalars().all()
    )
    closed: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []

    for pos in active_positions:
        last_res: dict[str, Any] = {}
        for _attempt in range(max(1, max_retries_per_position)):
            last_res = execute_paper_exit(
                db,
                account_uid=account_uid,
                position_uid=pos.position_uid,
                exit_reason="MANDATORY_SQUARE_OFF",
                as_of_timestamp=now,
                execution_freshness_max_seconds=execution_freshness_max_seconds,
                feed_connected=feed_connected,
                risk_cfg=cfg,
                settings=s,
            )
            if last_res.get("exited") or last_res.get("status") == "DUPLICATE_EXIT_REJECTED":
                break
        if last_res.get("exited"):
            closed.append(last_res)
        else:
            unresolved.append({"position_uid": pos.position_uid, "status": last_res.get("status"), "reason": last_res.get("reason")})

    return {
        "completed": len(unresolved) == 0,
        "entry_blocked": True,
        "closed_count": len(closed),
        "unresolved_count": len(unresolved),
        "closed": closed,
        "unresolved_positions": unresolved,
    }
