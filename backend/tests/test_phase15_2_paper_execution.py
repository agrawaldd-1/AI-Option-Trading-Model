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
)
from app.models.risk import (
    RiskCapitalAccount,
    RiskKillSwitchState,
    RiskTradeEvaluation,
    RiskTradeProposal,
)
from app.services.paper_trading import (
    InvalidOrderTransitionError,
    assert_account_invariants,
    compute_entry_charges_inr,
    execute_paper_entry,
    get_or_create_paper_account,
    reconstruct_portfolio_state,
    transition_paper_order,
)
from app.services.risk.configuration import load_risk_config
from tests.test_phase14_fyers_live import TestSessionLocal


def _paper_settings(enabled: bool = True) -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        PAPER_TRADING_ENABLED=enabled,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
    )


def _clean_all_test_tables(db) -> None:
    db.execute(text("DELETE FROM paper_position_events"))
    db.execute(text("DELETE FROM paper_daily_summaries"))
    db.execute(text("DELETE FROM paper_trades"))
    db.execute(text("DELETE FROM paper_positions"))
    db.execute(text("DELETE FROM paper_fills"))
    db.execute(text("DELETE FROM paper_orders"))
    db.execute(text("DELETE FROM paper_accounts"))
    db.execute(text("DELETE FROM risk_trade_proposals"))
    db.execute(text("DELETE FROM risk_trade_evaluations"))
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


# 2026-12-30 10:15 IST = 2026-12-30 04:45 UTC (NSE trading day, inside 09:45-14:45 IST)
DEFAULT_NOW = datetime(2026, 12, 30, 4, 45, 0, tzinfo=timezone.utc)
DEFAULT_EXPIRY = date(2027, 1, 7)


def _seed_fixtures(
    db,
    *,
    account_uid: str = "PAPER_EXEC_TEST",
    initial_capital: Decimal = Decimal("500000.0000"),
    ml_mode: str = "LIVE_SHADOW",
    ml_decision: str = "BUY_CE",
    ml_direction: str = "BUY_CE",
    raw_score: float = 0.45,
    proposal_status: str = "RISK_APPROVED",
    contract_symbol: str = "NSE:NIFTY2710724000CE",
    lot_size: int | None = 75,
    proposal_qty: int = 75,
    expiry_date: date | None = DEFAULT_EXPIRY,
    bid_price: Decimal = Decimal("120.00"),
    ask_price: Decimal = Decimal("121.00"),
    ask_quantity: int = 300,
    volume: int = 5000,
    oi: int = 50000,
    quote_age_sec: float = 2.0,
    quote_avail_delta_sec: float = 0.0,
    quote_source: str = "FYERS_LIVE_V3",
    create_quote: bool = True,
    kill_switch_state: str | None = None,
    now: datetime = DEFAULT_NOW,
) -> dict:
    cfg, _ = load_risk_config()
    pin = cfg.frozen_ml_pin
    acc = get_or_create_paper_account(db, account_uid=account_uid, initial_capital=initial_capital)

    if kill_switch_state is not None:
        db.add(
            RiskKillSwitchState(
                account_uid=acc.risk_account_uid,
                state=kill_switch_state,
                reason="test_ks",
                updated_by="pytest",
            )
        )

    inst = Instrument(
        provider="FYERS",
        provider_instrument_id=f"pid_{uuid.uuid4().hex[:10]}",
        exchange="NSE",
        underlying="NIFTY",
        symbol=contract_symbol,
        instrument_type="OPTION",
        option_type="CE",
        strike_price=Decimal("24000.0000"),
        expiry_date=expiry_date,
        lot_size=lot_size,
        tick_size=Decimal("0.0500"),
        metadata_source="fyers_master",
    )
    db.add(inst)
    db.flush()

    if create_quote:
        q_ts = now - timedelta(seconds=quote_age_sec)
        q_avail = q_ts + timedelta(seconds=quote_avail_delta_sec)
        db.add(
            OptionQuote(
                instrument_id=inst.id,
                event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
                exchange_timestamp=q_ts,
                received_at=q_ts,
                available_at=q_avail,
                last_traded_price=(bid_price + ask_price) / Decimal("2"),
                bid_price=bid_price,
                ask_price=ask_price,
                bid_quantity=300,
                ask_quantity=ask_quantity,
                volume=volume,
                open_interest=oi,
                data_source=quote_source,
            )
        )

    ml_log = MLResearchDecisionLog(
        mode=ml_mode,
        as_of_timestamp=now,
        inference_timestamp=now,
        decision_timestamp=now - timedelta(minutes=5),
        available_at=now,
        model_uid=pin.model_uid,
        model_version="11b11",
        policy_version=pin.policy_version,
        horizon_minutes=pin.horizon_minutes,
        raw_movement_score=raw_score,
        calibrated_movement_probability=0.55,
        threshold_value=pin.raw_threshold,
        strategy_direction=ml_direction,
        strategy_name="momentum_breakout",
        decision=ml_decision,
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
        strategy_direction=ml_direction,
        source_episode_key=ep_key,
        ml_model_uid=pin.model_uid,
        ml_policy_version=pin.policy_version,
        raw_movement_score=raw_score,
        ml_threshold=pin.raw_threshold,
        contract_symbol=contract_symbol,
        lot_size=lot_size or 75,
        permissible_lots=1,
        net_risk_reward=2.0,
        risk_decision=proposal_status,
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
        contract_symbol=contract_symbol,
        option_type="CE",
        strike_price=24000.0,
        expiry_date=expiry_date or DEFAULT_EXPIRY,
        lot_size=lot_size or 75,
        lots=max(1, proposal_qty // (lot_size or 75)),
        quantity=proposal_qty,
        entry_price=121.0,
        stop_loss_price=95.0,
        target_price=175.0,
        estimated_charges_inr=30.0,
        estimated_slippage_inr=45.0,
        required_capital_inr=9150.0,
        net_risk_inr=1950.0,
        net_reward_inr=4050.0,
        net_risk_reward=2.0,
        max_premium_at_risk_inr=9150.0,
        status=proposal_status,
        execution_authorized=False,
    )
    db.add(prop)
    db.commit()
    return {"acc": acc, "inst": inst, "ml_log": ml_log, "proposal": prop, "cfg": cfg}


def test_01_genuine_bid_ask_fill_and_complete_monetary_accounting():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db)
        res = execute_paper_entry(
            db,
            account_uid="PAPER_EXEC_TEST",
            decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid,
            as_of_timestamp=DEFAULT_NOW,
            settings=_paper_settings(True),
        )
        assert res["executed"] is True
        assert res["status"] == "FILLED"
        assert res["paper_only"] is True
        assert res["execution_authorized"] is False
        assert res["fill_qty"] == 75
        # Side-aware BUY fill uses ask (121.00) + adverse entry slippage (> 121.00)
        fill_price = Decimal(res["fill_price"])
        assert fill_price > Decimal("121.0000")
        cost_basis = Decimal(res["cost_basis_inr"])
        charges = Decimal(res["entry_charges_inr"])
        assert charges > Decimal("0.0000")
        assert cost_basis == (fill_price * Decimal(75)).quantize(Decimal("0.0001"))

        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_EXEC_TEST")).scalar_one()
        assert_account_invariants(acc)
        assert acc.open_positions_count == 1
        assert acc.daily_trades_count == 1
        assert acc.position_cost_basis == cost_basis
        assert acc.total_charges_inr == charges
        assert acc.available_cash == Decimal("500000.0000") - cost_basis - charges

        risk_acc = db.execute(select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == acc.risk_account_uid)).scalar_one()
        assert Decimal(str(risk_acc.available_cash)) == acc.available_cash

        recon = reconstruct_portfolio_state(db, account_uid="PAPER_EXEC_TEST")
        assert recon["reconstructed_matches_ledger"] is True
        assert recon["drift"]["available_cash_diff"] == "0.0000"
        assert recon["open_positions_count"] == 1
    finally:
        db.close()


def test_02_no_trade_decision_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, ml_decision="NO_TRADE")
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "NON_DIRECTIONAL_ML_DECISION:NO_TRADE"
    finally:
        db.close()


def test_03_ml_below_threshold_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, raw_score=0.20)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "FROZEN_ML_PIN_OR_THRESHOLD_FAILED"
    finally:
        db.close()


def test_04_risk_proposal_not_approved_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, proposal_status="REJECTED")
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "RISK_PROPOSAL_NOT_APPROVED:REJECTED"
    finally:
        db.close()


def test_05_missing_genuine_option_quote_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, create_quote=False)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "MISSING_GENUINE_OPTION_QUOTE"
    finally:
        db.close()


def test_06_stale_option_quote_expired():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, quote_age_sec=20.0)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["status"] == "EXPIRED"
        assert res["reason"] == "STALE_OPTION_QUOTE_FOR_EXECUTION"
    finally:
        db.close()


def test_07_future_option_quote_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, quote_age_sec=-5.0)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "FUTURE_OPTION_QUOTE_REJECTED"
    finally:
        db.close()


def test_08_non_fyers_quote_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, quote_source="HISTORICAL_SYNTHETIC")
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "MISSING_GENUINE_OPTION_QUOTE"
    finally:
        db.close()


def test_09_invalid_lot_size_or_non_whole_lot_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, lot_size=75, proposal_qty=100)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "INVALID_WHOLE_LOT_QUANTITY"
    finally:
        db.close()


def test_10_excessive_bid_ask_spread_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, bid_price=Decimal("100.00"), ask_price=Decimal("110.00"))
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "QUOTE_SPREAD_OR_LIQUIDITY_FAILED"
    finally:
        db.close()


def test_11_insufficient_ask_depth_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, proposal_qty=75, ask_quantity=25)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert "DEPTH" in res["reason"] or "FILL" in res["reason"] or "LIQUIDITY" in res["reason"]
    finally:
        db.close()


def test_12_insufficient_available_cash_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, initial_capital=Decimal("5000.0000"), proposal_qty=75, ask_price=Decimal("121.00"))
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "INSUFFICIENT_AVAILABLE_CASH"
        assert db.execute(select(PaperFill)).scalars().all() == []
        assert db.execute(select(PaperPosition)).scalars().all() == []
    finally:
        db.close()


def test_13_duplicate_signal_rejected_idempotently():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db)
        res1 = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        res2 = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res1["executed"] is True
        assert res2["executed"] is False
        assert res2["status"] == "DUPLICATE_REJECTED"
        assert len(db.execute(select(PaperOrder)).scalars().all()) == 1
        assert len(db.execute(select(PaperFill)).scalars().all()) == 1
        assert len(db.execute(select(PaperPosition)).scalars().all()) == 1
    finally:
        db.close()


def test_14_concurrent_execution_atomicity():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db)
        ml_id = fx["ml_log"].id
        prop_uid = fx["proposal"].proposal_uid
    finally:
        db.close()

    def _worker(_i: int):
        s_db = TestSessionLocal()
        try:
            return execute_paper_entry(
                s_db, account_uid="PAPER_EXEC_TEST", decision_log_id=ml_id,
                proposal_uid=prop_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
            )
        finally:
            s_db.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker, range(4)))

    filled = [r for r in results if r.get("executed") is True]
    dups = [r for r in results if r.get("status") == "DUPLICATE_REJECTED"]
    assert len(filled) == 1
    assert len(dups) == 3

    db2 = TestSessionLocal()
    try:
        assert len(db2.execute(select(PaperPosition)).scalars().all()) == 1
    finally:
        db2.close()


def test_15_rollback_on_db_failure_leaves_balances_untouched(monkeypatch):
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db)

        def _boom(*_args, **_kwargs):
            raise RuntimeError("simulated_db_failure")

        monkeypatch.setattr("app.services.paper_trading.execution.sync_risk_capital_account", _boom)
        with pytest.raises(RuntimeError, match="simulated_db_failure"):
            execute_paper_entry(
                db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
                proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
            )
        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_EXEC_TEST")).scalar_one()
        assert acc.available_cash == Decimal("500000.0000")
        assert acc.position_cost_basis == Decimal("0.0000")
        assert acc.open_positions_count == 0
        assert db.execute(select(PaperOrder)).scalars().all() == []
        assert db.execute(select(PaperFill)).scalars().all() == []
    finally:
        db.close()


def test_16_charges_applied_once_and_capital_conservation():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        expected_charges = compute_entry_charges_inr(
            entry_price=float(res["fill_price"]), quantity=int(res["fill_qty"]), cfg=fx["cfg"]
        )
        assert Decimal(res["entry_charges_inr"]) == expected_charges
        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_EXEC_TEST")).scalar_one()
        assert acc.available_cash + acc.position_cost_basis + acc.total_charges_inr == acc.initial_capital
        assert acc.total_equity == acc.initial_capital - acc.total_charges_inr
    finally:
        db.close()


def test_17_paper_entry_window_0945_to_1445_ist_enforced():
    db = TestSessionLocal()
    try:
        # 09:30 IST = 04:00 UTC (before 09:45 IST paper window, even though >= 09:25 research baseline)
        _clean_all_test_tables(db)
        t_early = datetime(2026, 12, 30, 4, 0, 0, tzinfo=timezone.utc)
        fx1 = _seed_fixtures(db, now=t_early)
        res1 = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx1["ml_log"].id,
            proposal_uid=fx1["proposal"].proposal_uid, as_of_timestamp=t_early, settings=_paper_settings(True),
        )
        assert res1["executed"] is False
        assert res1["reason"] == "OUTSIDE_PAPER_ENTRY_WINDOW_0945_1445_IST"

        # 14:45 IST = 09:15 UTC (exact cutoff is exclusive)
        _clean_all_test_tables(db)
        t_cutoff = datetime(2026, 12, 30, 9, 15, 0, tzinfo=timezone.utc)
        fx2 = _seed_fixtures(db, now=t_cutoff)
        res2 = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx2["ml_log"].id,
            proposal_uid=fx2["proposal"].proposal_uid, as_of_timestamp=t_cutoff, settings=_paper_settings(True),
        )
        assert res2["executed"] is False
        assert res2["reason"] == "OUTSIDE_PAPER_ENTRY_WINDOW_0945_1445_IST"

        # 09:45 IST = 04:15 UTC (exact start is inclusive)
        _clean_all_test_tables(db)
        t_start = datetime(2026, 12, 30, 4, 15, 0, tzinfo=timezone.utc)
        fx3 = _seed_fixtures(db, now=t_start)
        res3 = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx3["ml_log"].id,
            proposal_uid=fx3["proposal"].proposal_uid, as_of_timestamp=t_start, settings=_paper_settings(True),
        )
        assert res3["executed"] is True
    finally:
        db.close()


def test_18_disabled_paper_trading_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db)
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(False),
        )
        assert res["executed"] is False
        assert res["reason"] == "PAPER_TRADING_DISABLED"
    finally:
        db.close()


def test_19_historical_or_replay_mode_rejected():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, ml_mode="HISTORICAL_REPLAY")
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "NON_LIVE_SHADOW_MODE_REJECTED:HISTORICAL_REPLAY"
    finally:
        db.close()


def test_20_invalid_order_lifecycle_transitions_raise():
    o = PaperOrder(
        account_id=1, order_uid="pord_test", idempotency_key="k1",
        contract_symbol="NSE:NIFTY2710724000CE", side="BUY", order_type="MARKET_PAPER_ENTRY",
        requested_qty=75, lot_size=75, reserved_amount_inr=Decimal("0"), status="CREATED",
        decision_timestamp=DEFAULT_NOW, eligible_at=DEFAULT_NOW,
    )
    with pytest.raises(InvalidOrderTransitionError):
        transition_paper_order(o, "FILLED")
    transition_paper_order(o, "RISK_APPROVED")
    transition_paper_order(o, "PENDING_FILL")
    transition_paper_order(o, "FILLED")
    with pytest.raises(InvalidOrderTransitionError):
        transition_paper_order(o, "CANCELLED")


def test_21_kill_switch_halt_blocks_execution():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, kill_switch_state="HALTED")
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "KILL_SWITCH_HALTED"
    finally:
        db.close()


def test_22_expiry_day_contract_blocked():
    db = TestSessionLocal()
    try:
        _clean_all_test_tables(db)
        fx = _seed_fixtures(db, expiry_date=date(2026, 12, 30))
        res = execute_paper_entry(
            db, account_uid="PAPER_EXEC_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=DEFAULT_NOW, settings=_paper_settings(True),
        )
        assert res["executed"] is False
        assert res["reason"] == "CONTRACT_EXPIRED_OR_EXPIRY_DAY_BLOCKED"
    finally:
        db.close()


def test_23_zero_broker_api_calls_and_safety_flags():
    import app.services.paper_trading.execution as exec_mod

    src = open(exec_mod.__file__, encoding="utf-8").read()
    assert "place_order" not in src
    assert "FyersClient" not in src
    assert "execution_authorized=False" in src
    assert "paper_only=True" in src
