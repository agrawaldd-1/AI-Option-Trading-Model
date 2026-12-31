from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.models.paper_trading import PaperAccount, PaperOrder
from app.services.paper_trading import (
    DuplicateReservationError,
    InsufficientCapitalError,
    PaperAuthorizationError,
    RiskLimitBreachedError,
    assert_account_invariants,
    check_paper_authorization,
    check_risk_account_consistency,
    get_or_create_paper_account,
    reconstruct_portfolio_state,
    release_reservation,
    reserve_capital,
)
from app.services.risk.configuration import load_risk_config
from app.services.scheduler import verify_frozen_artifact_checksums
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


def _clean_paper_tables(db) -> None:
    db.execute(text("DELETE FROM paper_position_events"))
    db.execute(text("DELETE FROM paper_daily_summaries"))
    db.execute(text("DELETE FROM paper_trades"))
    db.execute(text("DELETE FROM paper_positions"))
    db.execute(text("DELETE FROM paper_fills"))
    db.execute(text("DELETE FROM paper_orders"))
    db.execute(text("DELETE FROM paper_accounts"))
    db.commit()


def test_paper_authorization_disabled_by_default_and_safety_locks():
    default_s = get_settings()
    assert default_s.PAPER_TRADING_ENABLED is False
    assert default_s.LIVE_TRADING_ENABLED is False
    assert default_s.FYERS_ORDER_EXECUTION_ENABLED is False
    assert default_s.DB_PROFILE == "LOCAL_RESEARCH"
    assert "neon.tech" not in default_s.DATABASE_URL

    ok, reason = check_paper_authorization(_paper_settings(enabled=False))
    assert ok is False and reason == "PAPER_TRADING_DISABLED"

    chk = verify_frozen_artifact_checksums()
    assert chk["all_matched"] is True


def test_idempotent_account_creation_and_configurable_capital():
    db = TestSessionLocal()
    try:
        _clean_paper_tables(db)
        acc1 = get_or_create_paper_account(db, account_uid="PAPER_TEST_1", initial_capital=Decimal("250000.0000"))
        assert acc1.initial_capital == Decimal("250000.0000")
        assert acc1.available_cash == Decimal("250000.0000")
        assert acc1.paper_only is True
        assert acc1.execution_authorized is False

        # Modifying balance + syncing risk state, then calling get_or_create again must NOT reset balance
        from app.services.paper_trading.portfolio import sync_risk_capital_account

        acc1.available_cash = Decimal("240000.0000")
        acc1.reserved_capital = Decimal("10000.0000")
        sync_risk_capital_account(db, acc1)
        db.commit()

        acc2 = get_or_create_paper_account(db, account_uid="PAPER_TEST_1", initial_capital=Decimal("999999.0000"))
        assert acc2.id == acc1.id
        assert acc2.initial_capital == Decimal("250000.0000")
        assert acc2.available_cash == Decimal("240000.0000")
        assert_account_invariants(acc2)

        cons = check_risk_account_consistency(db, account_uid="PAPER_TEST_1")
        assert cons["consistent"] is True
    finally:
        db.close()


def test_reserve_release_duplicate_insufficient_and_rollback():
    db = TestSessionLocal()
    s_on = _paper_settings(enabled=True)
    s_off = _paper_settings(enabled=False)
    try:
        _clean_paper_tables(db)
        acc = get_or_create_paper_account(db, account_uid="PAPER_TEST_2", initial_capital=Decimal("100000.0000"))

        # Disabled by default fails closed
        with pytest.raises(PaperAuthorizationError):
            reserve_capital(
                db, account_uid="PAPER_TEST_2", reservation_uid="res_0", amount_inr=5000,
                contract_symbol="NSE:NIFTY2710525250CE", settings=s_off,
            )

        # Valid reservation (<= 40% capital exposure limit = 40,000)
        ord1 = reserve_capital(
            db, account_uid="PAPER_TEST_2", reservation_uid="res_1", amount_inr=Decimal("15000.0000"),
            contract_symbol="NSE:NIFTY2710525250CE", requested_qty=75, lot_size=75, settings=s_on,
        )
        assert ord1.status == "RESERVED"
        db.refresh(acc)
        assert acc.available_cash == Decimal("85000.0000")
        assert acc.reserved_capital == Decimal("15000.0000")

        # Duplicate reservation rejected & rolls back cleanly
        with pytest.raises(DuplicateReservationError):
            reserve_capital(
                db, account_uid="PAPER_TEST_2", reservation_uid="res_1", amount_inr=Decimal("15000.0000"),
                contract_symbol="NSE:NIFTY2710525250CE", settings=s_on,
            )
        db.refresh(acc)
        assert acc.available_cash == Decimal("85000.0000")

        # Exposure / insufficient capital limit triggers rollback
        with pytest.raises(RiskLimitBreachedError):
            reserve_capital(
                db, account_uid="PAPER_TEST_2", reservation_uid="res_too_big", amount_inr=Decimal("50000.0000"),
                contract_symbol="NSE:NIFTY2710525250CE", settings=s_on,
            )
        cfg, _ = load_risk_config()
        cfg.capital.max_capital_exposure_pct = 1.0
        with pytest.raises(InsufficientCapitalError):
            reserve_capital(
                db, account_uid="PAPER_TEST_2", reservation_uid="res_over_cash", amount_inr=Decimal("90000.0000"),
                contract_symbol="NSE:NIFTY2710525250CE", risk_cfg=cfg, settings=s_on,
            )
        db.refresh(acc)
        assert acc.available_cash == Decimal("85000.0000")

        # Release reservation restores available_cash
        rel = release_reservation(db, account_uid="PAPER_TEST_2", reservation_uid="res_1")
        assert rel.status == "CANCELLED"
        db.refresh(acc)
        assert acc.available_cash == Decimal("100000.0000")
        assert acc.reserved_capital == Decimal("0.0000")
        assert_account_invariants(acc)
    finally:
        db.close()


def test_concurrent_reservation_protection_and_restart_reconstruction():
    db = TestSessionLocal()
    try:
        _clean_paper_tables(db)
        get_or_create_paper_account(db, account_uid="PAPER_CONC", initial_capital=Decimal("500000.0000"))
    finally:
        db.close()

    s_on = _paper_settings(enabled=True)

    def _try_reserve():
        sdb = TestSessionLocal()
        try:
            reserve_capital(
                sdb, account_uid="PAPER_CONC", reservation_uid="conc_same_key",
                amount_inr=Decimal("25000.0000"), contract_symbol="NSE:NIFTY2710525250CE",
                requested_qty=75, lot_size=75, settings=s_on,
            )
            return "OK"
        except DuplicateReservationError:
            return "DUPLICATE"
        finally:
            sdb.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: _try_reserve(), range(2)))
    assert sorted(outcomes) == ["DUPLICATE", "OK"]

    db2 = TestSessionLocal()
    try:
        recon = reconstruct_portfolio_state(db2, account_uid="PAPER_CONC")
        assert recon["invariants_ok"] is True
        assert recon["reconstructed_matches_ledger"] is True
        assert recon["active_reservations_count"] == 1
    finally:
        db2.close()


def test_ist_daily_and_weekly_rollover_boundaries():
    db = TestSessionLocal()
    s_on = _paper_settings(enabled=True)
    try:
        _clean_paper_tables(db)
        # Friday 2026-12-25 15:00 IST (09:30 UTC)
        t_fri = datetime(2026, 12, 25, 9, 30, tzinfo=timezone.utc)
        acc = get_or_create_paper_account(db, account_uid="PAPER_IST", initial_capital=Decimal("500000.0000"), as_of_timestamp=t_fri)
        acc.daily_realized_pnl = Decimal("-1500.0000")
        acc.weekly_realized_pnl = Decimal("-4000.0000")
        acc.daily_trades_count = 3
        db.commit()

        # Monday 2026-12-28 10:00 IST (04:30 UTC) -> new IST day AND new IST week
        t_mon = datetime(2026, 12, 28, 4, 30, tzinfo=timezone.utc)
        reserve_capital(
            db, account_uid="PAPER_IST", reservation_uid="mon_res", amount_inr=Decimal("10000.0000"),
            contract_symbol="NSE:NIFTY2710525250CE", as_of_timestamp=t_mon, settings=s_on,
        )
        db.refresh(acc)
        assert acc.daily_realized_pnl == Decimal("0.0000")
        assert acc.weekly_realized_pnl == Decimal("0.0000")
        assert acc.daily_trades_count == 0
    finally:
        db.close()
