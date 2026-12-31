from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
import httpx
from sqlalchemy import select, text

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.options_analysis import OptionQuote
from app.models.paper_trading import PaperNotificationOutbox
from app.services.notifications import (
    TelegramNotifier,
    dispatch_pending_paper_notifications,
    enqueue_paper_notification,
    handle_telegram_command,
    redact_secrets,
)
from app.services.paper_trading import (
    authorize_paper_session,
    execute_paper_entry,
    execute_paper_exit,
    generate_paper_daily_summary,
    reconcile_daily_ledger,
    revoke_paper_session,
)
from tests.test_phase14_fyers_live import TestSessionLocal
from tests.test_phase15_4_paper_integration_and_recovery import _clean_all, _seed_signal

Base.metadata.create_all(bind=TestSessionLocal.kw["bind"])

ENTRY_NOW = datetime(2026, 12, 30, 4, 45, 0, tzinfo=timezone.utc)
SESS_DATE = date(2026, 12, 30)


def _tg_settings(*, alerts_enabled: bool = True) -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        RISK_OPERATOR_ID="operator_darshan",
        PAPER_TRADING_ENABLED=True,
        PAPER_SESSION_AUTHORIZED=True,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
        TELEGRAM_ALERTS_ENABLED=alerts_enabled,
        TELEGRAM_BOT_TOKEN="123456789:MockTelegramBotTokenSecretValueXYZ",
        TELEGRAM_CHAT_ID="99887766",
        TELEGRAM_ALLOWED_CHAT_IDS=["99887766"],
        TELEGRAM_WEBHOOK_SECRET="whsec_test_12345678",
        TELEGRAM_MAX_RETRIES=0,
    )


def _clean_outbox(db) -> None:
    db.execute(text("DELETE FROM paper_notification_outbox"))
    db.commit()


def test_01_outbox_dedup_mocked_dispatch_retry_dead_letter_and_recovery():
    db = TestSessionLocal()
    try:
        _clean_outbox(db)
        s = _tg_settings(alerts_enabled=True)

        # Idempotent enqueue
        r1 = enqueue_paper_notification(
            db, account_uid="PAPER_TG", event_type="PAPER_ENTRY_FILLED",
            dedup_key="entry_dedup_1", payload={"contract_symbol": "NSE:NIFTY2710724000CE"}, settings=s,
        )
        r2 = enqueue_paper_notification(
            db, account_uid="PAPER_TG", event_type="PAPER_ENTRY_FILLED",
            dedup_key="entry_dedup_1", payload={"contract_symbol": "NSE:NIFTY2710724000CE"}, settings=s,
        )
        assert r1.outbox_uid == r2.outbox_uid
        assert len(db.execute(select(PaperNotificationOutbox)).scalars().all()) == 1

        # Mock HTTP 500 -> FAILED_RETRYABLE
        def _fail_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"ok": False})

        fail_notifier = TelegramNotifier(settings=s, http_client=httpx.Client(transport=httpx.MockTransport(_fail_handler)))
        d1 = dispatch_pending_paper_notifications(db, notifier=fail_notifier, settings=s, as_of_timestamp=ENTRY_NOW)
        assert d1["failed"] == 1
        row = db.execute(select(PaperNotificationOutbox).where(PaperNotificationOutbox.dedup_key == "entry_dedup_1")).scalar_one()
        assert row.status == "FAILED_RETRYABLE"
        assert row.attempts == 1

        # After backoff window, mock HTTP 200 -> SENT (restart recovery)
        sent_payloads = []

        def _ok_handler(request: httpx.Request) -> httpx.Response:
            sent_payloads.append(request.content.decode("utf-8"))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

        ok_notifier = TelegramNotifier(settings=s, http_client=httpx.Client(transport=httpx.MockTransport(_ok_handler)))
        d2 = dispatch_pending_paper_notifications(
            db, notifier=ok_notifier, settings=s, as_of_timestamp=ENTRY_NOW + timedelta(minutes=2)
        )
        assert d2["sent"] == 1
        db.refresh(row)
        assert row.status == "SENT"
        assert len(sent_payloads) == 1

        # Exhausting max_attempts transitions to DEAD_LETTER
        enqueue_paper_notification(
            db, account_uid="PAPER_TG", event_type="PAPER_KILL_SWITCH_HALT",
            dedup_key="dead_1", payload={"reason": "test"}, max_attempts=1, settings=s,
        )
        d3 = dispatch_pending_paper_notifications(db, notifier=fail_notifier, settings=s, as_of_timestamp=ENTRY_NOW)
        assert d3["failed"] == 1
        dead_row = db.execute(select(PaperNotificationOutbox).where(PaperNotificationOutbox.dedup_key == "dead_1")).scalar_one()
        assert dead_row.status == "DEAD_LETTER"
    finally:
        db.close()


def test_02_lifecycle_entry_exit_recon_daily_report_outbox_integration():
    db = TestSessionLocal()
    try:
        _clean_outbox(db)
        _clean_all(db)
        s = _tg_settings(alerts_enabled=True)
        fx = _seed_signal(db, account_uid="PAPER_TG")

        authorize_paper_session(
            db, account_uid="PAPER_TG", session_date_ist=SESS_DATE,
            operator_id="operator_darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        ent = execute_paper_entry(
            db, account_uid="PAPER_TG", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        assert ent["executed"] is True

        t_exit = ENTRY_NOW + timedelta(minutes=10)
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
        ex = execute_paper_exit(
            db, account_uid="PAPER_TG", position_uid=ent["position_uid"],
            exit_reason="TARGET_EXIT", as_of_timestamp=t_exit, settings=s,
        )
        assert ex["exited"] is True
        generate_paper_daily_summary(db, account_uid="PAPER_TG", session_date_ist=SESS_DATE, as_of_timestamp=t_exit)
        revoke_paper_session(
            db, account_uid="PAPER_TG", session_date_ist=SESS_DATE,
            operator_id="operator_darshan", operator_api_key="b" * 24, reason="eod", as_of_timestamp=t_exit, settings=s,
        )

        # Force reconciliation failure alert
        fx["acc"].available_cash = Decimal("1.0000")
        db.commit()
        reconcile_daily_ledger(db, account_uid="PAPER_TG", session_date_ist=SESS_DATE, as_of_timestamp=t_exit)

        ev_types = {r.event_type for r in db.execute(select(PaperNotificationOutbox)).scalars().all()}
        assert "PAPER_SESSION_AUTHORIZED" in ev_types
        assert "PAPER_ENTRY_FILLED" in ev_types
        assert "PAPER_EXIT_FILLED" in ev_types
        assert "PAPER_DAILY_REPORT" in ev_types
        assert "PAPER_SESSION_REVOKED" in ev_types
        assert "PAPER_RECONCILIATION_FAILED" in ev_types
    finally:
        db.close()


def test_03_read_only_telegram_commands_and_authorization():
    db = TestSessionLocal()
    try:
        s = _tg_settings(alerts_enabled=True)
        # Unauthorized chat rejected
        unauth = handle_telegram_command(db, chat_id="11111111", text="/paper_status", settings=s)
        assert unauth["authorized"] is False

        for cmd in ("/paper_status", "/paper_account", "/paper_positions", "/paper_trades", "/paper_summary", "/paper_recon"):
            res = handle_telegram_command(db, chat_id="99887766", text=cmd, settings=s)
            assert res["authorized"] is True
            assert res["command"] == cmd
            assert s.TELEGRAM_BOT_TOKEN not in res["reply"]
            assert s.RISK_OPERATOR_API_KEY not in res["reply"]
    finally:
        db.close()


def test_04_secret_redaction_and_outbox_api_endpoints(monkeypatch):
    s = _tg_settings(alerts_enabled=False)
    raw = f"token={s.TELEGRAM_BOT_TOKEN} key={s.RISK_OPERATOR_API_KEY} db=postgresql://u:secretpass@host/db"
    red = redact_secrets(raw, s)
    assert s.TELEGRAM_BOT_TOKEN not in red
    assert s.RISK_OPERATOR_API_KEY not in red
    assert "secretpass" not in red

    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.notifications.get_settings", lambda: s)
    monkeypatch.setattr("app.services.notifications.paper_notifications.get_settings", lambda: s)

    def _override_db():
        d = TestSessionLocal()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        assert client.get("/api/v1/notifications/paper/outbox").status_code == 401
        r_ok = client.get("/api/v1/notifications/paper/outbox", headers={"X-Risk-Auth-Token": "b" * 24})
        assert r_ok.status_code == 200
        d_ok = client.post("/api/v1/notifications/paper/dispatch", headers={"X-Risk-Auth-Token": "b" * 24})
        assert d_ok.status_code == 200
        assert d_ok.json()["reason"] == "TELEGRAM_ALERTS_DISABLED"
    finally:
        app.dependency_overrides.clear()
