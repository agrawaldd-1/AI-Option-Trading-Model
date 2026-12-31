from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

from sqlalchemy import select, text

from app.core.config import Settings
from app.db.base import Base
from app.models.options_analysis import OptionQuote
from app.models.paper_trading import PaperAccount, PaperOrder, PaperPosition, PaperSession
from app.services.paper_trading import (
    PaperDeadlineMonitorWorker,
    authorize_paper_session,
    execute_paper_entry,
    get_or_create_paper_account,
    recover_paper_account_state,
    revoke_paper_session,
    run_paper_deadline_tick,
)
from tests.test_phase14_fyers_live import TestSessionLocal
from tests.test_phase15_4_paper_integration_and_recovery import _clean_all, _seed_signal

Base.metadata.create_all(bind=TestSessionLocal.kw["bind"])

ENTRY_NOW = datetime(2026, 12, 30, 4, 45, 0, tzinfo=timezone.utc)
SESS_DATE = date(2026, 12, 30)


def _settings() -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        PAPER_TRADING_ENABLED=True,
        PAPER_SESSION_AUTHORIZED=True,
        PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS=15.0,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
    )


def test_a1_1515_square_off_deadline_triggers_without_new_quote():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _settings()
        fx = _seed_signal(db)
        authorize_paper_session(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, operator_id="darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s)
        entry = execute_paper_entry(db, account_uid="PAPER_154_TEST", decision_log_id=fx["ml_log"].id, proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s)
        assert entry["executed"] is True

        # At 15:15 IST with NO new quote: deadline tick attempts square-off (not waiting for 15:30) and moves to PENDING_EXIT without fabricating fill
        t_1515 = datetime(2026, 12, 30, 9, 45, 0, tzinfo=timezone.utc)
        tick = run_paper_deadline_tick(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_1515, settings=s)
        assert tick["entry_closed"] is True
        assert tick["square_off_attempted"] is True
        assert tick["square_off_result"]["completed"] is False
        assert tick["square_off_result"]["unresolved_positions"][0]["status"] == "PENDING_EXIT"

        sess = db.execute(select(PaperSession).where(PaperSession.account_uid == "PAPER_154_TEST")).scalar_one()
        assert sess.status == "SQUARE_OFF"

        # When a fresh quote arrives at 15:16 IST, next deadline tick closes it
        t_1516 = datetime(2026, 12, 30, 9, 46, 0, tzinfo=timezone.utc)
        db.add(
            OptionQuote(
                instrument_id=fx["inst"].id,
                event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
                exchange_timestamp=t_1516 - timedelta(seconds=1),
                received_at=t_1516 - timedelta(seconds=1),
                available_at=t_1516 - timedelta(seconds=1),
                last_traded_price=Decimal("130.50"),
                bid_price=Decimal("130.00"),
                ask_price=Decimal("131.00"),
                bid_quantity=300,
                ask_quantity=300,
                volume=5000,
                open_interest=50000,
                data_source="FYERS_LIVE_V3",
            )
        )
        db.commit()
        tick2 = run_paper_deadline_tick(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_1516, settings=s)
        assert tick2["square_off_result"]["closed_count"] == 1
    finally:
        db.close()


def test_a2_holding_timeout_without_new_quotes_and_restart_after_cutoffs():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _settings()
        fx = _seed_signal(db)
        authorize_paper_session(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, operator_id="darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s)
        execute_paper_entry(db, account_uid="PAPER_154_TEST", decision_log_id=fx["ml_log"].id, proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s)

        # After 60m with stale quote -> no fabricated fill, entry_blocked=True
        t_61m = ENTRY_NOW + timedelta(minutes=61)
        tick = run_paper_deadline_tick(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_61m, settings=s)
        assert tick["monitoring_result"]["stale_count"] == 1
        assert tick["monitoring_result"]["entry_blocked"] is True

        # Simulated restart after 14:45 IST entry cutoff -> session transitions to ENTRY_CLOSED
        t_1446 = datetime(2026, 12, 30, 9, 16, 0, tzinfo=timezone.utc)
        tick_cut = run_paper_deadline_tick(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_1446, settings=s)
        assert tick_cut["entry_closed"] is True
        sess = db.execute(select(PaperSession).where(PaperSession.account_uid == "PAPER_154_TEST")).scalar_one()
        assert sess.status == "ENTRY_CLOSED"
    finally:
        db.close()


def test_a3_active_reservation_preserved_and_concurrent_recovery_and_dup_session():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _settings()
        acc = get_or_create_paper_account(db, account_uid="PAPER_154_TEST")
        acc.available_cash = Decimal("490000.0000")
        acc.reserved_capital = Decimal("10000.0000")
        db.add(
            PaperOrder(
                account_id=acc.id,
                order_uid="pord_active_res",
                idempotency_key="res_active_1",
                contract_symbol="NSE:NIFTY2710724000CE",
                side="BUY",
                order_type="RESERVATION",
                requested_qty=75,
                lot_size=75,
                reserved_amount_inr=Decimal("10000.0000"),
                status="RESERVED",
                decision_timestamp=ENTRY_NOW,
                eligible_at=ENTRY_NOW,
                created_at=ENTRY_NOW,
            )
        )
        db.commit()

        # Recovery 5 seconds later must preserve active reservation (< 120s TTL)
        rec1 = recover_paper_account_state(db, account_uid="PAPER_154_TEST", as_of_timestamp=ENTRY_NOW + timedelta(seconds=5))
        assert "pord_active_res" in rec1["preserved_active_reservations"]
        assert rec1["released_stale_reservations"] == []

        # Concurrent recovery after TTL expires (> 120s) releases exactly once
        def _rec_worker(_i: int):
            s_db = TestSessionLocal()
            try:
                return recover_paper_account_state(s_db, account_uid="PAPER_154_TEST", as_of_timestamp=ENTRY_NOW + timedelta(seconds=200))
            finally:
                s_db.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(_rec_worker, range(4)))
        released_total = sum(len(r["released_stale_reservations"]) for r in res)
        assert released_total == 1

        # Concurrent duplicate session authorization creates exactly 1 row
        def _auth_worker(_i: int):
            s_db = TestSessionLocal()
            try:
                return authorize_paper_session(
                    s_db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE,
                    operator_id="darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s,
                ).session_uid
            finally:
                s_db.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            uids = set(pool.map(_auth_worker, range(4)))
        assert len(uids) == 1
    finally:
        db.close()


def test_a4_revocation_retains_monitoring_and_duplicate_worker_blocked():
    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _settings()
        fx = _seed_signal(db)
        authorize_paper_session(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, operator_id="darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s)
        execute_paper_entry(db, account_uid="PAPER_154_TEST", decision_log_id=fx["ml_log"].id, proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s)
        revoke_paper_session(db, account_uid="PAPER_154_TEST", session_date_ist=SESS_DATE, operator_id="darshan", operator_api_key="b" * 24, reason="test_revoke", as_of_timestamp=ENTRY_NOW + timedelta(minutes=1), settings=s)

        # Monitoring & safe SL exit still work after revocation
        t_sl = ENTRY_NOW + timedelta(minutes=5)
        db.add(
            OptionQuote(
                instrument_id=fx["inst"].id,
                event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
                exchange_timestamp=t_sl - timedelta(seconds=1),
                received_at=t_sl - timedelta(seconds=1),
                available_at=t_sl - timedelta(seconds=1),
                last_traded_price=Decimal("90.50"),
                bid_price=Decimal("90.00"),
                ask_price=Decimal("91.00"),
                bid_quantity=300,
                ask_quantity=300,
                volume=5000,
                open_interest=50000,
                data_source="FYERS_LIVE_V3",
            )
        )
        db.commit()
        tick = run_paper_deadline_tick(db, account_uid="PAPER_154_TEST", as_of_timestamp=t_sl, settings=s)
        assert tick["monitoring_result"]["exited_count"] == 1

        # Duplicate monitor worker blocked
        w = PaperDeadlineMonitorWorker(poll_interval_seconds=60.0)
        try:
            assert w.start(TestSessionLocal, account_uid="PAPER_154_TEST", settings=s) is True
            assert w.start(TestSessionLocal, account_uid="PAPER_154_TEST", settings=s) is False
        finally:
            w.stop(timeout_sec=2.0)
    finally:
        db.close()
