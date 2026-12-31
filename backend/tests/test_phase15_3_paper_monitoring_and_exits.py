from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select, text

from app.core.config import Settings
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
from app.models.risk import (
    RiskCapitalAccount,
    RiskKillSwitchState,
    RiskTradeEvaluation,
    RiskTradeProposal,
)
from app.services.paper_trading import (
    assert_account_invariants,
    check_paper_session_authorization,
    compute_entry_charges_inr,
    compute_exit_charges_inr,
    execute_manual_paper_exit,
    execute_paper_entry,
    execute_paper_exit,
    get_or_create_paper_account,
    monitor_open_positions,
    reconstruct_portfolio_state,
    run_mandatory_square_off,
)
from app.services.risk.configuration import load_risk_config
from tests.test_phase14_fyers_live import TestSessionLocal


def _paper_settings(enabled: bool = True, session_auth: bool = True, freshness_sec: float = 15.0) -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        PAPER_TRADING_ENABLED=enabled,
        PAPER_SESSION_AUTHORIZED=session_auth,
        PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS=freshness_sec,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
    )


def _clean_all(db) -> None:
    db.execute(text("DELETE FROM paper_position_events"))
    db.execute(text("DELETE FROM paper_daily_summaries"))
    db.execute(text("DELETE FROM paper_trades"))
    db.execute(text("DELETE FROM paper_positions"))
    db.execute(text("DELETE FROM paper_fills"))
    db.execute(text("DELETE FROM paper_orders"))
    db.execute(text("DELETE FROM paper_accounts"))
    db.execute(text("DELETE FROM risk_trade_proposals"))
    db.execute(text("DELETE FROM risk_trade_evaluations"))
    db.execute(text("DELETE FROM risk_kill_switch_events"))
    db.execute(text("DELETE FROM risk_kill_switch_states"))
    db.execute(text("DELETE FROM risk_capital_accounts"))
    db.execute(text("DELETE FROM ml_research_decision_logs"))
    db.execute(
        text(
            "DELETE FROM option_quotes WHERE instrument_id IN "
            "(SELECT id FROM instruments WHERE symbol = 'NSE:NIFTY2710724000CE')"
        )
    )
    db.execute(text("DELETE FROM instruments WHERE symbol = 'NSE:NIFTY2710724000CE'"))
    db.commit()


# 2026-12-30 10:15 IST = 04:45 UTC
ENTRY_NOW = datetime(2026, 12, 30, 4, 45, 0, tzinfo=timezone.utc)
DEFAULT_EXPIRY = date(2027, 1, 7)


def _add_quote(
    db,
    *,
    inst_id: int,
    ts: datetime,
    bid: Decimal,
    ask: Decimal,
    bid_qty: int = 300,
    ask_qty: int = 300,
    volume: int = 5000,
    oi: int = 50000,
    data_source: str = "FYERS_LIVE_V3",
    avail_at: datetime | None = None,
    local_seq: int | None = None,
) -> OptionQuote:
    q = OptionQuote(
        instrument_id=inst_id,
        event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
        exchange_timestamp=ts,
        received_at=ts,
        available_at=avail_at or ts,
        local_sequence=local_seq,
        last_traded_price=(bid + ask) / Decimal("2"),
        bid_price=bid,
        ask_price=ask,
        bid_quantity=bid_qty,
        ask_quantity=ask_qty,
        volume=volume,
        open_interest=oi,
        data_source=data_source,
    )
    db.add(q)
    db.commit()
    return q


def _open_position(
    db,
    *,
    account_uid: str = "PAPER_MON_TEST",
    initial_capital: Decimal = Decimal("500000.0000"),
    entry_bid: Decimal = Decimal("120.00"),
    entry_ask: Decimal = Decimal("121.00"),
    sl_price: float = 95.0,
    target_price: float = 175.0,
    now: datetime = ENTRY_NOW,
) -> dict:
    cfg, _ = load_risk_config()
    pin = cfg.frozen_ml_pin
    acc = get_or_create_paper_account(db, account_uid=account_uid, initial_capital=initial_capital)

    inst = Instrument(
        provider="FYERS",
        provider_instrument_id=f"pid_{uuid.uuid4().hex[:10]}",
        exchange="NSE",
        underlying="NIFTY",
        symbol="NSE:NIFTY2710724000CE",
        instrument_type="OPTION",
        option_type="CE",
        strike_price=Decimal("24000.0000"),
        expiry_date=DEFAULT_EXPIRY,
        lot_size=75,
        tick_size=Decimal("0.0500"),
        metadata_source="fyers_master",
    )
    db.add(inst)
    db.flush()

    _add_quote(db, inst_id=inst.id, ts=now - timedelta(seconds=1), bid=entry_bid, ask=entry_ask)

    ml_log = MLResearchDecisionLog(
        mode="LIVE_SHADOW",
        as_of_timestamp=now,
        inference_timestamp=now,
        decision_timestamp=now - timedelta(minutes=5),
        available_at=now,
        model_uid=pin.model_uid,
        model_version="11b11",
        policy_version=pin.policy_version,
        horizon_minutes=pin.horizon_minutes,
        raw_movement_score=0.45,
        calibrated_movement_probability=0.55,
        threshold_value=pin.raw_threshold,
        strategy_direction="BUY_CE",
        strategy_name="momentum_breakout",
        decision="BUY_CE",
        rejection_reasons_json=[],
        feature_provenance_json={"source": "test"},
        execution_authorized=False,
    )
    db.add(ml_log)
    db.flush()

    ep_key = f"ep_{uuid.uuid4().hex[:10]}"
    ev = RiskTradeEvaluation(
        evaluation_uid=f"rev_{uuid.uuid4().hex[:12]}",
        mode="LIVE_SHADOW",
        config_version=cfg.version,
        account_uid=acc.risk_account_uid,
        decision_timestamp=now - timedelta(minutes=5),
        available_at=now,
        as_of_timestamp=now,
        strategy_name="momentum_breakout",
        strategy_direction="BUY_CE",
        source_episode_key=ep_key,
        ml_model_uid=pin.model_uid,
        ml_policy_version=pin.policy_version,
        raw_movement_score=0.45,
        ml_threshold=pin.raw_threshold,
        contract_symbol=inst.symbol,
        lot_size=75,
        permissible_lots=1,
        net_risk_reward=2.0,
        risk_decision="RISK_APPROVED",
        rejection_reasons_json=[],
        details_json={},
        execution_authorized=False,
    )
    db.add(ev)
    db.flush()

    prop = RiskTradeProposal(
        proposal_uid=f"rprop_{uuid.uuid4().hex[:12]}",
        evaluation_id=ev.id,
        mode="LIVE_SHADOW",
        config_version=cfg.version,
        account_uid=acc.risk_account_uid,
        decision_timestamp=now - timedelta(minutes=5),
        source_episode_key=ep_key,
        ml_model_uid=pin.model_uid,
        ml_policy_version=pin.policy_version,
        contract_symbol=inst.symbol,
        option_type="CE",
        strike_price=24000.0,
        expiry_date=DEFAULT_EXPIRY,
        lot_size=75,
        lots=1,
        quantity=75,
        entry_price=float(entry_ask),
        stop_loss_price=sl_price,
        target_price=target_price,
        estimated_charges_inr=30.0,
        estimated_slippage_inr=45.0,
        required_capital_inr=9150.0,
        net_risk_inr=1950.0,
        net_reward_inr=4050.0,
        net_risk_reward=2.0,
        max_premium_at_risk_inr=9150.0,
        status="RISK_APPROVED",
        execution_authorized=False,
    )
    db.add(prop)
    db.commit()

    entry_res = execute_paper_entry(
        db,
        account_uid=account_uid,
        decision_log_id=ml_log.id,
        proposal_uid=prop.proposal_uid,
        as_of_timestamp=now,
        settings=_paper_settings(True),
    )
    assert entry_res["executed"] is True
    pos = db.execute(select(PaperPosition).where(PaperPosition.position_uid == entry_res["position_uid"])).scalar_one()
    return {"acc": acc, "inst": inst, "pos": pos, "entry_res": entry_res, "cfg": cfg}


def test_01_successful_stop_loss_exit():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db, sl_price=95.0, target_price=175.0)
        t_exit = ENTRY_NOW + timedelta(minutes=10)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("94.50"), ask=Decimal("95.50"))
        mon = monitor_open_positions(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_exit, settings=_paper_settings(True))
        assert mon["exited_count"] == 1
        assert mon["open_positions_remaining"] == 0
        assert mon["positions"][0]["trigger"] == "STOP_LOSS_EXIT"
        pos = db.execute(select(PaperPosition).where(PaperPosition.position_uid == fx["pos"].position_uid)).scalar_one()
        assert pos.status == "CLOSED"
    finally:
        db.close()


def test_02_successful_target_exit():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db, sl_price=95.0, target_price=175.0)
        t_exit = ENTRY_NOW + timedelta(minutes=12)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("176.00"), ask=Decimal("177.00"))
        mon = monitor_open_positions(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_exit, settings=_paper_settings(True))
        assert mon["exited_count"] == 1
        assert mon["positions"][0]["trigger"] == "TARGET_EXIT"
        trd = db.execute(select(PaperTrade)).scalar_one()
        assert trd.exit_reason == "TARGET_EXIT"
        assert trd.net_pnl_inr > Decimal("0")
    finally:
        db.close()


def test_03_gap_through_stop_loss():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db, sl_price=95.0, target_price=175.0)
        t_exit = ENTRY_NOW + timedelta(minutes=5)
        # Gap down well below SL (70.00 < 95.00): exit fills at genuine bid - slippage, NOT at SL price
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("70.00"), ask=Decimal("71.00"))
        mon = monitor_open_positions(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_exit, settings=_paper_settings(True))
        assert mon["exited_count"] == 1
        trd = db.execute(select(PaperTrade)).scalar_one()
        assert trd.exit_price < Decimal("70.0000")
        assert trd.exit_reason == "STOP_LOSS_EXIT"
    finally:
        db.close()


def test_04_simultaneous_exit_triggers_deterministic_priority():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db, sl_price=95.0, target_price=175.0)
        # At 15:16 IST (>= 15:15 square-off), > 60m held, AND bid <= SL AND kill switch HALTED -> KILL_SWITCH_EXIT wins
        t_sqoff = datetime(2026, 12, 30, 9, 46, 0, tzinfo=timezone.utc)
        db.add(RiskKillSwitchState(account_uid=fx["acc"].risk_account_uid, state="HALTED", reason="test", updated_by="pytest"))
        db.commit()
        _add_quote(db, inst_id=fx["inst"].id, ts=t_sqoff - timedelta(seconds=1), bid=Decimal("80.00"), ask=Decimal("81.00"))
        mon = monitor_open_positions(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_sqoff, settings=_paper_settings(True))
        assert mon["positions"][0]["trigger"] == "KILL_SWITCH_EXIT"
    finally:
        db.close()


def test_05_max_holding_time_60m_exit():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db, sl_price=95.0, target_price=175.0)
        t_60m = ENTRY_NOW + timedelta(minutes=60)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_60m - timedelta(seconds=1), bid=Decimal("130.00"), ask=Decimal("131.00"))
        mon = monitor_open_positions(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_60m, settings=_paper_settings(True))
        assert mon["exited_count"] == 1
        assert mon["positions"][0]["trigger"] == "MAX_HOLDING_TIME_EXIT"
    finally:
        db.close()


def test_06_mandatory_square_off_at_1515_ist():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        # 15:15 IST = 09:45 UTC
        t_1515 = datetime(2026, 12, 30, 9, 45, 0, tzinfo=timezone.utc)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_1515 - timedelta(seconds=1), bid=Decimal("135.00"), ask=Decimal("136.00"))
        sq = run_mandatory_square_off(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_1515, settings=_paper_settings(True))
        assert sq["completed"] is True
        assert sq["entry_blocked"] is True
        assert sq["closed_count"] == 1
        assert sq["unresolved_count"] == 0
    finally:
        db.close()


def test_07_missing_exit_quote_preserves_exposure():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        # Delete all quotes for instrument so exit quote is missing
        db.execute(text("DELETE FROM option_quotes WHERE instrument_id = :iid"), {"iid": fx["inst"].id})
        db.commit()
        res = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="STOP_LOSS_EXIT", as_of_timestamp=ENTRY_NOW + timedelta(minutes=5), settings=_paper_settings(True),
        )
        assert res["exited"] is False
        assert res["status"] == "PENDING_EXIT"
        assert res["reason"] == "MISSING_GENUINE_EXIT_QUOTE"
        assert db.execute(select(PaperTrade)).scalars().all() == []
        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_MON_TEST")).scalar_one()
        assert acc.open_positions_count == 1
        assert_account_invariants(acc)
    finally:
        db.close()


def test_08_stale_exit_quote_preserves_exposure():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_later = ENTRY_NOW + timedelta(minutes=2)
        res = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_later, settings=_paper_settings(True),
        )
        assert res["exited"] is False
        assert res["status"] == "PENDING_EXIT"
        assert res["reason"] == "STALE_EXIT_QUOTE"
    finally:
        db.close()


def test_09_future_exit_quote_rejected():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        db.execute(text("DELETE FROM option_quotes WHERE instrument_id = :iid"), {"iid": fx["inst"].id})
        db.commit()
        t_eval = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_eval + timedelta(seconds=10), bid=Decimal("150.00"), ask=Decimal("151.00"))
        res = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_eval, settings=_paper_settings(True),
        )
        assert res["exited"] is False
        assert res["reason"] == "FUTURE_EXIT_QUOTE_REJECTED"
    finally:
        db.close()


def test_10_insufficient_bid_depth_defers_exit():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_exit = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("180.00"), ask=Decimal("181.00"), bid_qty=25)
        res = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        assert res["exited"] is False
        assert res["status"] == "PENDING_EXIT"
    finally:
        db.close()


def test_11_feed_disconnect_and_reconnect_recovery():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_disc = ENTRY_NOW + timedelta(minutes=5)
        mon1 = monitor_open_positions(
            db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_disc, feed_connected=False, settings=_paper_settings(True)
        )
        assert mon1["feed_status"] == "DISCONNECTED"
        assert mon1["entry_blocked"] is True
        assert mon1["exited_count"] == 0

        # Reconnect with fresh quote hitting target
        t_reconn = ENTRY_NOW + timedelta(minutes=6)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_reconn - timedelta(seconds=1), bid=Decimal("180.00"), ask=Decimal("181.00"))
        mon2 = monitor_open_positions(
            db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_reconn, feed_connected=True, settings=_paper_settings(True)
        )
        assert mon2["feed_status"] == "LIVE"
        assert mon2["exited_count"] == 1
    finally:
        db.close()


def test_12_duplicate_exit_prevention():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_exit = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("180.00"), ask=Decimal("181.00"))
        r1 = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        r2 = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        assert r1["exited"] is True
        assert r2["exited"] is False
        assert r2["status"] == "DUPLICATE_EXIT_REJECTED"
        assert len(db.execute(select(PaperTrade)).scalars().all()) == 1
    finally:
        db.close()


def test_13_concurrent_exit_attempts_atomicity():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        pos_uid = fx["pos"].position_uid
        t_exit = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("180.00"), ask=Decimal("181.00"))
    finally:
        db.close()

    def _worker(_i: int):
        s_db = TestSessionLocal()
        try:
            return execute_paper_exit(
                s_db, account_uid="PAPER_MON_TEST", position_uid=pos_uid,
                exit_reason="TARGET_EXIT", as_of_timestamp=t_exit, settings=_paper_settings(True),
            )
        finally:
            s_db.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker, range(4)))

    assert len([r for r in results if r.get("exited") is True]) == 1
    assert len([r for r in results if r.get("status") == "DUPLICATE_EXIT_REJECTED"]) == 3


def test_14_restart_with_open_positions_reconstructs_state():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        recon = reconstruct_portfolio_state(db, account_uid="PAPER_MON_TEST")
        assert recon["reconstructed_matches_ledger"] is True
        assert recon["open_positions_count"] == 1
        t_mtm = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_mtm - timedelta(seconds=1), bid=Decimal("140.00"), ask=Decimal("141.00"))
        mon = monitor_open_positions(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_mtm, settings=_paper_settings(True))
        assert mon["open_positions_remaining"] == 1
        recon2 = reconstruct_portfolio_state(db, account_uid="PAPER_MON_TEST")
        assert recon2["reconstructed_matches_ledger"] is True
    finally:
        db.close()


def test_15_restart_with_pending_exits_retries_and_closes():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_stale = ENTRY_NOW + timedelta(minutes=2)
        res_pend = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="STOP_LOSS_EXIT", as_of_timestamp=t_stale, settings=_paper_settings(True),
        )
        assert res_pend["status"] == "PENDING_EXIT"

        # After restart, fresh quote arrives and monitor retries pending exit
        t_fresh = ENTRY_NOW + timedelta(minutes=3)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_fresh - timedelta(seconds=1), bid=Decimal("90.00"), ask=Decimal("91.00"))
        mon = monitor_open_positions(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_fresh, settings=_paper_settings(True))
        assert mon["exited_count"] == 1
        assert mon["open_positions_remaining"] == 0
    finally:
        db.close()


def test_16_transaction_rollback_preserves_balances(monkeypatch):
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_exit = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("180.00"), ask=Decimal("181.00"))
        cash_before = Decimal(fx["entry_res"]["available_cash_after"])

        def _boom(*_args, **_kwargs):
            raise RuntimeError("simulated_exit_db_failure")

        monkeypatch.setattr("app.services.paper_trading.position_monitor.sync_risk_capital_account", _boom)
        with pytest.raises(RuntimeError, match="simulated_exit_db_failure"):
            execute_paper_exit(
                db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
                exit_reason="TARGET_EXIT", as_of_timestamp=t_exit, settings=_paper_settings(True),
            )
        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_MON_TEST")).scalar_one()
        assert acc.available_cash == cash_before
        assert acc.open_positions_count == 1
        assert db.execute(select(PaperTrade)).scalars().all() == []
    finally:
        db.close()


def test_17_entry_and_exit_charges_applied_once_and_18_exact_pnl_and_19_capital_conservation():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_exit = ENTRY_NOW + timedelta(minutes=10)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("180.00"), ask=Decimal("181.00"))
        res = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        assert res["exited"] is True
        entry_chg = compute_entry_charges_inr(
            entry_price=float(fx["entry_res"]["fill_price"]), quantity=75, cfg=fx["cfg"]
        )
        exit_chg = compute_exit_charges_inr(
            exit_price=float(res["fill_price"]), quantity=75, cfg=fx["cfg"]
        )
        assert Decimal(res["exit_charges_inr"]) == exit_chg
        assert Decimal(res["total_trade_charges_inr"]) == entry_chg + exit_chg
        assert Decimal(res["net_pnl_inr"]) == Decimal(res["gross_pnl_inr"]) - (entry_chg + exit_chg)

        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_MON_TEST")).scalar_one()
        assert_account_invariants(acc)
        assert acc.total_charges_inr == entry_chg + exit_chg
        assert acc.available_cash == Decimal("500000.0000") + Decimal(res["net_pnl_inr"])
        assert acc.total_equity == acc.available_cash
        recon = reconstruct_portfolio_state(db, account_uid="PAPER_MON_TEST")
        assert recon["reconstructed_matches_ledger"] is True
    finally:
        db.close()


def test_20_kill_switch_exit_and_auto_halt():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db, initial_capital=Decimal("50000.0000"), sl_price=95.0)
        # Huge drop causing >2% daily loss (1000+ INR on 50,000 capital) triggers auto kill-switch halt
        t_exit = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("50.00"), ask=Decimal("51.00"))
        res = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="STOP_LOSS_EXIT", as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        assert res["exited"] is True
        ks = db.execute(select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == fx["acc"].risk_account_uid)).scalar_one()
        assert ks.state == "HALTED"
    finally:
        db.close()


def test_21_market_close_with_unresolved_exposure():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        # 15:30 IST = 10:00 UTC (market closed)
        t_close = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
        sq = run_mandatory_square_off(db, account_uid="PAPER_MON_TEST", as_of_timestamp=t_close, settings=_paper_settings(True))
        assert sq["completed"] is False
        assert sq["unresolved_count"] == 1
        assert sq["unresolved_positions"][0]["status"] == "UNRESOLVED_EXIT"
        assert sq["unresolved_positions"][0]["reason"] == "UNRESOLVED_MARKET_CLOSED"
        pos = db.execute(select(PaperPosition).where(PaperPosition.position_uid == fx["pos"].position_uid)).scalar_one()
        assert pos.status == "UNRESOLVED_EXIT"
        assert db.execute(select(PaperTrade)).scalars().all() == []
    finally:
        db.close()


def test_22_manual_exit_and_zero_broker_calls():
    import app.services.paper_trading.position_monitor as pm_mod

    src = open(pm_mod.__file__, encoding="utf-8").read()
    assert "place_order" not in src
    assert "FyersClient" not in src
    assert "execution_authorized=False" in src

    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        t_exit = ENTRY_NOW + timedelta(minutes=5)
        _add_quote(db, inst_id=fx["inst"].id, ts=t_exit - timedelta(seconds=1), bid=Decimal("130.00"), ask=Decimal("131.00"))
        unauth = execute_manual_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            authorized_by="", operator_api_key="", as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        assert unauth["exited"] is False
        assert unauth["reason"] == "MANUAL_EXIT_AUTHORIZATION_REQUIRED"

        bad_key = execute_manual_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            authorized_by="operator_darshan", operator_api_key="wrong_key", as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        assert bad_key["exited"] is False
        assert bad_key["reason"] == "MANUAL_EXIT_AUTHORIZATION_REQUIRED"

        auth_res = execute_manual_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            authorized_by="operator_darshan", operator_api_key="b" * 24, as_of_timestamp=t_exit, settings=_paper_settings(True),
        )
        assert auth_res["exited"] is True
        assert auth_res["exit_reason"] == "MANUAL_EXIT"
    finally:
        db.close()


def test_23_paper_session_authorization_and_configurable_freshness():
    ok_no_sess, err_no_sess = check_paper_session_authorization(_paper_settings(enabled=True, session_auth=False))
    assert ok_no_sess is False
    assert err_no_sess == "PAPER_SESSION_NOT_AUTHORIZED"

    ok_sess, err_sess = check_paper_session_authorization(_paper_settings(enabled=True, session_auth=True))
    assert ok_sess is True
    assert err_sess is None

    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _open_position(db)
        # Quote is 18s old: rejected at default 15s, accepted when configured to 20s
        t_18s = ENTRY_NOW + timedelta(seconds=17)
        r_strict = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_18s, settings=_paper_settings(True, freshness_sec=15.0),
        )
        assert r_strict["exited"] is False
        assert r_strict["reason"] == "STALE_EXIT_QUOTE"

        r_cfg = execute_paper_exit(
            db, account_uid="PAPER_MON_TEST", position_uid=fx["pos"].position_uid,
            exit_reason="TARGET_EXIT", as_of_timestamp=t_18s, settings=_paper_settings(True, freshness_sec=20.0),
        )
        assert r_cfg["exited"] is True
    finally:
        db.close()
