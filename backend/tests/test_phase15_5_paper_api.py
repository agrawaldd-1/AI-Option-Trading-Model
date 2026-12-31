from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.options_analysis import OptionQuote
from app.models.paper_trading import PaperPosition
from app.services.paper_trading import (
    execute_paper_entry,
    generate_paper_daily_summary,
    get_or_create_paper_account,
)
from tests.test_phase14_fyers_live import TestSessionLocal
from tests.test_phase15_4_paper_integration_and_recovery import _clean_all, _seed_signal

Base.metadata.create_all(bind=TestSessionLocal.kw["bind"])

ENTRY_NOW = datetime(2026, 12, 30, 4, 45, 0, tzinfo=timezone.utc)
SESS_DATE = date(2026, 12, 30)


def _api_settings(enabled: bool = True, session_auth: bool = True) -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        RISK_OPERATOR_ID="operator_darshan",
        PAPER_TRADING_ENABLED=enabled,
        PAPER_SESSION_AUTHORIZED=session_auth,
        PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS=15.0,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
    )


def _override_db():
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _headers(token: str = "b" * 24) -> dict[str, str]:
    return {"X-Risk-Auth-Token": token}


def test_01_auth_enforcement_and_invalid_identifiers(monkeypatch):
    s = _api_settings(True, True)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.paper.get_settings", lambda: s)
    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        # Missing & invalid auth -> 401
        assert client.get("/api/v1/paper/status").status_code == 401
        assert client.get("/api/v1/paper/status", headers=_headers("wrong")).status_code == 401
        assert client.post("/api/v1/paper/kill-switch", json={"account_uid": "PAPER_155", "action": "RESET", "reason": "test"}).status_code == 401

        # Invalid account_uid -> 400; missing account -> 404
        assert client.get("/api/v1/paper/account?account_uid=bad!uid", headers=_headers()).status_code == 400
        assert client.get("/api/v1/paper/account?account_uid=NONEXISTENT_ACC", headers=_headers()).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_02_read_endpoints_empty_zero_trade_and_credential_redaction(monkeypatch):
    s = _api_settings(True, True)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.paper.get_settings", lambda: s)
    app.dependency_overrides[get_db] = _override_db
    db = TestSessionLocal()
    try:
        _clean_all(db)
        get_or_create_paper_account(db, account_uid="PAPER_155")
        generate_paper_daily_summary(db, account_uid="PAPER_155", session_date_ist=SESS_DATE, as_of_timestamp=ENTRY_NOW)

        client = TestClient(app)
        st = client.get("/api/v1/paper/status?account_uid=PAPER_155", headers=_headers())
        assert st.status_code == 200
        assert "b" * 24 not in st.text
        assert "a" * 32 not in st.text

        acc = client.get("/api/v1/paper/account?account_uid=PAPER_155", headers=_headers())
        assert acc.status_code == 200
        assert acc.json()["initial_capital"] == "500000.0000"

        ds = client.get("/api/v1/paper/daily-summary?account_uid=PAPER_155", headers=_headers())
        assert ds.status_code == 200
        assert ds.json()["items"][0]["win_rate"] is None

        eq = client.get("/api/v1/paper/equity-curve?account_uid=PAPER_155", headers=_headers())
        assert eq.status_code == 200
        assert eq.json()["fabricated_points"] is False

        for ep in ("positions", "orders", "fills", "trades", "sessions", "reconciliation", "unresolved-positions"):
            r = client.get(f"/api/v1/paper/{ep}?account_uid=PAPER_155", headers=_headers())
            assert r.status_code == 200
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_03_session_authorize_revoke_manual_exit_reconcile_and_kill_switch(monkeypatch):
    s = _api_settings(True, True)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.paper.get_settings", lambda: s)
    monkeypatch.setattr("app.services.paper_trading.lifecycle_and_reconciliation.get_settings", lambda: s)
    monkeypatch.setattr("app.services.paper_trading.position_monitor.get_settings", lambda: s)
    app.dependency_overrides[get_db] = _override_db
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _seed_signal(db, account_uid="PAPER_155")
        client = TestClient(app)

        # Non-trading day (Sunday 2026-12-27) rejected
        bad_day = client.post(
            "/api/v1/paper/session/authorize",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "session_date_ist": "2026-12-27"},
        )
        assert bad_day.status_code == 400

        # Valid trading day authorization & duplicate idempotency
        ok_auth = client.post(
            "/api/v1/paper/session/authorize",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "session_date_ist": "2026-12-30", "idempotency_key": "auth_1"},
        )
        assert ok_auth.status_code == 200
        uid1 = ok_auth.json()["session_uid"]
        ok_dup = client.post(
            "/api/v1/paper/session/authorize",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "session_date_ist": "2026-12-30", "idempotency_key": "auth_1"},
        )
        assert ok_dup.status_code == 200
        assert ok_dup.json()["session_uid"] == uid1

        # Open position
        ent = execute_paper_entry(
            db, account_uid="PAPER_155", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        assert ent["executed"] is True
        pos_uid = ent["position_uid"]

        # Revoke session with open position -> safe exits preserved
        rev = client.post(
            "/api/v1/paper/session/revoke",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "session_date_ist": "2026-12-30", "reason": "operator_pause"},
        )
        assert rev.status_code == 200
        assert rev.json()["revoked"] is True
        assert rev.json()["safe_exits_preserved"] is True

        # Manual exit with stale/missing quote -> PENDING_EXIT (no fabricated fill)
        ex_stale = client.post(
            f"/api/v1/paper/positions/{pos_uid}/exit",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "reason": "manual_close"},
        )
        assert ex_stale.status_code == 200
        assert ex_stale.json()["exited"] is False
        assert ex_stale.json()["status"] in ("PENDING_EXIT", "UNRESOLVED_EXIT")

        # Kill switch halt & reset
        ks_halt = client.post(
            "/api/v1/paper/kill-switch",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "action": "HALT", "reason": "audit_halt"},
        )
        assert ks_halt.status_code == 200
        ks_reset = client.post(
            "/api/v1/paper/kill-switch",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "action": "RESET", "reason": "audit_reset"},
        )
        assert ks_reset.status_code == 200

        # Reconciliation endpoint
        rec = client.post(
            "/api/v1/paper/reconcile",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "session_date_ist": "2026-12-30"},
        )
        assert rec.status_code == 200
        assert rec.json()["status"] == "PASSED"
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_04_concurrent_manual_exit_atomicity_and_unresolved_blocking(monkeypatch):
    s = _api_settings(True, True)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.paper.get_settings", lambda: s)
    monkeypatch.setattr("app.services.paper_trading.position_monitor.get_settings", lambda: s)
    app.dependency_overrides[get_db] = _override_db
    db = TestSessionLocal()
    try:
        _clean_all(db)
        fx = _seed_signal(db, account_uid="PAPER_155")
        ent = execute_paper_entry(
            db, account_uid="PAPER_155", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        pos_uid = ent["position_uid"]
        # Mark position UNRESOLVED_EXIT and verify authorization endpoint rejects with 409
        pos = db.execute(select(PaperPosition).where(PaperPosition.position_uid == pos_uid)).scalar_one()
        pos.status = "UNRESOLVED_EXIT"
        db.commit()

        client = TestClient(app)
        unres_list = client.get("/api/v1/paper/unresolved-positions?account_uid=PAPER_155", headers=_headers())
        assert unres_list.status_code == 200
        assert unres_list.json()["count"] == 1

        auth_blk = client.post(
            "/api/v1/paper/session/authorize",
            headers=_headers(),
            json={"account_uid": "PAPER_155", "session_date_ist": "2026-12-31"},
        )
        assert auth_blk.status_code == 409
        assert "UNRESOLVED" in auth_blk.text

        # Concurrent manual exit attempts via API -> at most 1 succeeds (here market closed/stale -> 0 exited, all safe)
        def _hit(_i: int):
            c = TestClient(app)
            return c.post(f"/api/v1/paper/positions/{pos_uid}/exit", headers=_headers(), json={"account_uid": "PAPER_155", "reason": "dup"}).json()

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(_hit, range(3)))
        assert all(r["exited"] is False for r in res)
    finally:
        db.close()
        app.dependency_overrides.clear()
