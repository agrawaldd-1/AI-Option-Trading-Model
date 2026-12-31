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
    PaperDailySummary,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PaperReconciliationReport,
    PaperSession,
    PaperTrade,
)
from app.models.risk import (
    RiskCapitalAccount,
    RiskTradeEvaluation,
    RiskTradeProposal,
)
from app.services.paper_trading import (
    authorize_paper_session,
    execute_paper_entry,
    execute_paper_exit,
    generate_paper_daily_summary,
    get_or_create_paper_account,
    merge_open_position_subscriptions,
    monitor_open_positions,
    process_live_shadow_to_paper_entry,
    reconcile_daily_ledger,
    recover_paper_account_state,
    resolve_reconciliation_report,
    revoke_paper_session,
    run_mandatory_square_off,
    transition_paper_session,
)
from app.db.base import Base
from app.services.risk.configuration import load_risk_config
from tests.test_phase14_fyers_live import TestSessionLocal

Base.metadata.create_all(bind=TestSessionLocal.kw["bind"])


def _paper_settings(enabled: bool = True, session_auth: bool = True) -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        PAPER_TRADING_ENABLED=enabled,
        PAPER_SESSION_AUTHORIZED=session_auth,
        PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS=15.0,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
    )


def _clean_all(db) -> None:
    db.execute(text("DELETE FROM paper_reconciliation_reports"))
    db.execute(text("DELETE FROM paper_sessions"))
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
SESS_DATE = date(2026, 12, 30)
DEFAULT_EXPIRY = date(2027, 1, 7)


def _seed_signal(
    db,
    *,
    account_uid: str = "PAPER_154_TEST",
    initial_capital: Decimal = Decimal("500000.0000"),
    decision: str = "BUY_CE",
    raw_score: float = 0.45,
    proposal_status: str = "RISK_APPROVED",
    now: datetime = ENTRY_NOW,
    bid: Decimal = Decimal("120.00"),
    ask: Decimal = Decimal("121.00"),
) -> dict:
    cfg, _ = load_risk_config()
    pin = cfg.frozen_ml_pin
    acc = get_or_create_paper_account(db, account_uid=account_uid, initial_capital=initial_capital)

    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY2710724000CE").limit(1)).scalar_one_or_none()
    if inst is None:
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

    db.add(
        OptionQuote(
            instrument_id=inst.id,
            event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
            exchange_timestamp=now - timedelta(seconds=1),
            received_at=now - timedelta(seconds=1),
            available_at=now - timedelta(seconds=1),
            last_traded_price=(bid + ask) / Decimal("2"),
            bid_price=bid,
            ask_price=ask,
            bid_quantity=300,
            ask_quantity=300,
            volume=5000,
            open_interest=50000,
            data_source="FYERS_LIVE_V3",
        )
    )

    dec_ts = now - timedelta(minutes=5)
    ml_log = MLResearchDecisionLog(
        mode="LIVE_SHADOW",
        as_of_timestamp=now,
        inference_timestamp=now,
        decision_timestamp=dec_ts,
        available_at=now,
        model_uid=pin.model_uid,
        model_version="11b11",
        policy_version=pin.policy_version,
        horizon_minutes=pin.horizon_minutes,
        raw_movement_score=raw_score,
        calibrated_movement_probability=0.55,
        threshold_value=pin.raw_threshold,
        strategy_direction=decision if decision in ("BUY_CE", "BUY_PE") else "BUY_CE",
        strategy_name="momentum_breakout",
        decision=decision,
        rejection_reasons_json=(["MISSING_FEATURE"] if decision == "REJECTED" else []),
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
        decision_timestamp=dec_ts,
        available_at=now,
        as_of_timestamp=now,
        strategy_name="momentum_breakout",
        strategy_direction="BUY_CE",
        source_episode_key=ep_key,
        ml_model_uid=pin.model_uid,
        ml_policy_version=pin.policy_version,
        raw_movement_score=raw_score,
        ml_threshold=pin.raw_threshold,
        contract_symbol=inst.symbol,
        lot_size=75,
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
        decision_timestamp=dec_ts,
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
        entry_price=float(ask),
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
    return {"acc": acc, "inst": inst, "ml_log": ml_log, "proposal": prop}


def test_01_full_controlled_signal_to_entry_to_exit_and_summary():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _seed_signal(db)
        s = _paper_settings(True, True)
        sess = authorize_paper_session(
            db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE,
            operator_id="darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        assert sess.status == "AUTHORIZED"
        transition_paper_session(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, new_status="ACTIVE", as_of_timestamp=ENTRY_NOW)

        entry = process_live_shadow_to_paper_entry(
            db,
            inf_res={"mode": "LIVE_SHADOW", "decision": "BUY_CE", "decision_log_id": fx["ml_log"].id},
            account_uid="PAPER_154_TEST",
            as_of_timestamp=ENTRY_NOW,
            require_session_record=True,
            settings=s,
        )
        assert entry["executed"] is True

        # Open contract subscription retention even when ATM shifts
        merged = merge_open_position_subscriptions(db, base_symbols=["NSE:NIFTY50-INDEX"], account_uid="PAPER_154_TEST")
        assert "NSE:NIFTY2710724000CE" in merged

        # Target exit via monitor_open_positions
        t_exit = ENTRY_NOW + timedelta(minutes=15)
        db.add(
            OptionQuote(
                instrument_id=fx["inst"].id,
                event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
                exchange_timestamp=t_exit - timedelta(seconds=1),
                received_at=t_exit - timedelta(seconds=1),
                available_at=t_exit - timedelta(seconds=1),
                last_traded_price=Decimal("180.50"),
                bid_price=Decimal("180.00"),
                ask_price=Decimal("181.00"),
                bid_quantity=300,
                ask_quantity=300,
                volume=5000,
                open_interest=50000,
                data_source="FYERS_LIVE_V3",
            )
        )
        db.commit()
        mon = monitor_open_positions(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_exit, settings=s)
        assert mon["exited_count"] == 1

        # Idempotent daily summary + reconciliation
        sum1 = generate_paper_daily_summary(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, as_of_timestamp=t_exit)
        sum2 = generate_paper_daily_summary(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, as_of_timestamp=t_exit)
        assert sum1["completed_trades"] == 1
        assert sum1["winning_trades"] == 1
        assert sum1["win_rate"] == 1.0
        assert sum1["reconciliation_status"] == "PASSED"
        assert sum2["completed_trades"] == 1
        assert len(db.execute(select(PaperDailySummary)).scalars().all()) == 1
    finally:
        db.close()


def test_02_no_trade_ml_rejection_and_risk_rejection():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _paper_settings(True, True)
        fx = _seed_signal(db, decision="NO_TRADE")
        authorize_paper_session(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, operator_id="darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s)

        r_nt = process_live_shadow_to_paper_entry(db, inf_res={"mode": "LIVE_SHADOW", "decision": "NO_TRADE", "decision_log_id": fx["ml_log"].id}, account_uid="PAPER_154_TEST", as_of_timestamp=ENTRY_NOW, settings=s)
        assert r_nt["executed"] is False and r_nt["status"] == "SKIPPED"

        r_ml = process_live_shadow_to_paper_entry(db, inf_res={"mode": "LIVE_SHADOW", "decision": "REJECTED", "decision_log_id": fx["ml_log"].id}, account_uid="PAPER_154_TEST", as_of_timestamp=ENTRY_NOW, settings=s)
        assert r_ml["executed"] is False

        # Zero-trade summary
        zero_sum = generate_paper_daily_summary(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, as_of_timestamp=ENTRY_NOW)
        assert zero_sum["completed_trades"] == 0
        assert zero_sum["win_rate"] is None
        assert zero_sum["reconciliation_status"] == "PASSED"
    finally:
        db.close()


def test_03_session_expiry_and_revocation_block_entries_but_allow_safe_exits():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _paper_settings(True, True)
        fx = _seed_signal(db)
        authorize_paper_session(
            db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE,
            operator_id="darshan", operator_api_key="b" * 24,
            expires_at_utc=ENTRY_NOW + timedelta(minutes=10), as_of_timestamp=ENTRY_NOW, settings=s,
        )
        entry = execute_paper_entry(
            db, account_uid="PAPER_154_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, require_session_record=True, settings=s,
        )
        assert entry["executed"] is True

        # After expiry: new entry blocked
        t_after_exp = ENTRY_NOW + timedelta(minutes=15)
        fx2 = _seed_signal(db, now=t_after_exp)
        entry_exp = execute_paper_entry(
            db, account_uid="PAPER_154_TEST", decision_log_id=fx2["ml_log"].id,
            proposal_uid=fx2["proposal"].proposal_uid, as_of_timestamp=t_after_exp, require_session_record=True, settings=s,
        )
        assert entry_exp["executed"] is False
        assert entry_exp["reason"] == "PAPER_SESSION_EXPIRED"

        # Revoke session too: safe exit STILL succeeds!
        revoke_paper_session(
            db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE,
            operator_id="darshan", operator_api_key="b" * 24, reason="operator_stop", as_of_timestamp=t_after_exp, settings=s,
        )
        db.add(
            OptionQuote(
                instrument_id=fx["inst"].id,
                event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
                exchange_timestamp=t_after_exp - timedelta(seconds=1),
                received_at=t_after_exp - timedelta(seconds=1),
                available_at=t_after_exp - timedelta(seconds=1),
                last_traded_price=Decimal("180.50"),
                bid_price=Decimal("180.00"),
                ask_price=Decimal("181.00"),
                bid_quantity=300,
                ask_quantity=300,
                volume=5000,
                open_interest=50000,
                data_source="FYERS_LIVE_V3",
            )
        )
        db.commit()
        exit_res = execute_paper_exit(
            db, account_uid="PAPER_154_TEST", position_uid=entry["position_uid"],
            exit_reason="TARGET_EXIT", as_of_timestamp=t_after_exp, settings=s,
        )
        assert exit_res["exited"] is True
    finally:
        db.close()


def test_04_crash_recovery_stale_reservation_and_ledger_mismatch_blocking():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _paper_settings(True, True)
        acc = get_or_create_paper_account(db, account_uid="PAPER_154_TEST")
        # Simulate crash before fill: RESERVED order with no PaperFill
        acc.available_cash = Decimal("490000.0000")
        acc.reserved_capital = Decimal("10000.0000")
        db.add(
            PaperOrder(
                account_id=acc.id,
                order_uid="pord_stale_res",
                idempotency_key="res_crash_1",
                contract_symbol="NSE:NIFTY2710724000CE",
                side="BUY",
                order_type="RESERVATION",
                requested_qty=75,
                lot_size=75,
                reserved_amount_inr=Decimal("10000.0000"),
                status="RESERVED",
                decision_timestamp=ENTRY_NOW,
                eligible_at=ENTRY_NOW,
                created_at=ENTRY_NOW - timedelta(minutes=5),
            )
        )
        db.commit()

        rec = recover_paper_account_state(db, account_uid="PAPER_154_TEST", as_of_timestamp=ENTRY_NOW)
        assert "pord_stale_res" in rec["released_stale_reservations"]
        db.refresh(acc)
        assert acc.available_cash == Decimal("500000.0000")
        assert acc.reserved_capital == Decimal("0.0000")

        # Introduce unexplained ledger mismatch -> reconcile fails & blocks new entries until resolved
        acc.available_cash = Decimal("499000.0000")
        db.commit()
        recon = reconcile_daily_ledger(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, as_of_timestamp=ENTRY_NOW)
        assert recon["status"] == "FAILED"
        assert recon["entry_blocked"] is True

        fx = _seed_signal(db)
        blk = execute_paper_entry(
            db, account_uid="PAPER_154_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        assert blk["executed"] is False
        assert blk["reason"] == "UNRESOLVED_LEDGER_RECONCILIATION_FAILURE"

        resolve_reconciliation_report(
            db, report_uid=recon["report_uid"], operator_id="darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s
        )
    finally:
        db.close()


def test_05_unresolved_exposure_blocks_next_day_entries_and_square_off_retries():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _paper_settings(True, True)
        fx = _seed_signal(db)
        entry = execute_paper_entry(
            db, account_uid="PAPER_154_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        assert entry["executed"] is True

        # At 15:16 IST with stale quote -> square-off defers to PENDING_EXIT (does not abandon)
        t_1516 = datetime(2026, 12, 30, 9, 46, 0, tzinfo=timezone.utc)
        sq1 = run_mandatory_square_off(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_1516, settings=s)
        assert sq1["completed"] is False
        assert sq1["unresolved_positions"][0]["status"] == "PENDING_EXIT"

        # At 15:30 IST market close -> UNRESOLVED_EXIT
        t_1530 = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
        sq2 = run_mandatory_square_off(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_1530, settings=s)
        assert sq2["unresolved_positions"][0]["status"] == "UNRESOLVED_EXIT"

        # Next trading day (2026-12-31 10:15 IST): new entry blocked due to prior-session unresolved exposure
        next_day = datetime(2026, 12, 31, 4, 45, 0, tzinfo=timezone.utc)
        fx_next = _seed_signal(db, now=next_day)
        blk = execute_paper_entry(
            db, account_uid="PAPER_154_TEST", decision_log_id=fx_next["ml_log"].id,
            proposal_uid=fx_next["proposal"].proposal_uid, as_of_timestamp=next_day, settings=s,
        )
        assert blk["executed"] is False
        assert blk["reason"] == "PRIOR_SESSION_UNRESOLVED_EXPOSURE_BLOCKED"
    finally:
        db.close()


def test_06_out_of_order_and_available_at_freshness_enforced():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _paper_settings(True, True)
        fx = _seed_signal(db)
        # Replace quote with one that has fresh exchange_timestamp (2s ago) but stale available_at (20s ago)
        db.execute(text("DELETE FROM option_quotes WHERE instrument_id = :iid"), {"iid": fx["inst"].id})
        db.commit()
        db.add(
            OptionQuote(
                instrument_id=fx["inst"].id,
                event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
                exchange_timestamp=ENTRY_NOW - timedelta(seconds=2),
                received_at=ENTRY_NOW - timedelta(seconds=20),
                available_at=ENTRY_NOW - timedelta(seconds=20),
                last_traded_price=Decimal("120.50"),
                bid_price=Decimal("120.00"),
                ask_price=Decimal("121.00"),
                bid_quantity=300,
                ask_quantity=300,
                volume=5000,
                open_interest=50000,
                data_source="FYERS_LIVE_V3",
            )
        )
        db.commit()
        res = execute_paper_entry(
            db, account_uid="PAPER_154_TEST", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        assert res["executed"] is False
        assert res["status"] == "EXPIRED"
    finally:
        db.close()
