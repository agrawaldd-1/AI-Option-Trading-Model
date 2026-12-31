from concurrent.futures import ThreadPoolExecutor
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
from app.models.paper_trading import PaperNotificationOutbox, PaperPosition, PaperSession
from app.services.notifications import (
    PaperOutboxDispatcherWorker,
    TelegramNotifier,
    dispatch_pending_paper_notifications,
    enqueue_paper_notification,
    format_paper_telegram_event,
    get_outbox_overflow_dropped_count,
    handle_telegram_command,
)
from app.services.paper_trading import (
    authorize_paper_session,
    execute_paper_entry,
    execute_paper_exit,
    generate_paper_daily_summary,
    get_or_create_paper_account,
    monitor_open_positions,
    recover_paper_account_state,
    run_paper_deadline_tick,
)
from app.services.paper_trading.position_monitor import _auto_halt_kill_switch_if_breached
from app.services.risk.configuration import load_risk_config
from tests.test_phase14_fyers_live import TestSessionLocal
from tests.test_phase15_4_paper_integration_and_recovery import _clean_all, _seed_signal

Base.metadata.create_all(bind=TestSessionLocal.kw["bind"])

SESS_DATE = date(2026, 12, 30)
ENTRY_NOW = datetime(2026, 12, 30, 4, 45, 0, tzinfo=timezone.utc)  # 10:15 IST


def _tg_settings(*, alerts_enabled: bool = True, allowed_users: list[str] | None = None, rate_limit: int = 20) -> Settings:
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
        TELEGRAM_ALLOWED_USER_IDS=allowed_users or [],
        TELEGRAM_WEBHOOK_SECRET="whsec_test_12345678",
        TELEGRAM_MAX_RETRIES=0,
        TELEGRAM_RATE_LIMIT_PER_MIN=rate_limit,
    )


def _clean_outbox(db) -> None:
    db.execute(text("DELETE FROM paper_notification_outbox"))
    db.commit()


def test_01_deadline_lifecycle_events_and_zero_trade_report():
    db = TestSessionLocal()
    try:
        _clean_outbox(db)
        _clean_all(db)
        s = _tg_settings(alerts_enabled=True)
        get_or_create_paper_account(db, account_uid="PAPER_TG1")

        # Authorize session with expiry at 11:00 IST (05:30 UTC)
        authorize_paper_session(
            db,
            account_uid="PAPER_TG1",
            session_date_ist=SESS_DATE,
            operator_id="operator_darshan",
            operator_api_key="b" * 24,
            expires_at_utc=datetime(2026, 12, 30, 5, 30, 0, tzinfo=timezone.utc),
            as_of_timestamp=datetime(2026, 12, 30, 3, 30, 0, tzinfo=timezone.utc),
            settings=s,
        )

        # 09:20 IST -> SESSION_STARTED (OBSERVATION)
        run_paper_deadline_tick(
            db, account_uid="PAPER_TG1", as_of_timestamp=datetime(2026, 12, 30, 3, 50, 0, tzinfo=timezone.utc), settings=s
        )
        # 09:50 IST -> ENTRY_WINDOW_OPENED (ACTIVE)
        run_paper_deadline_tick(
            db, account_uid="PAPER_TG1", as_of_timestamp=datetime(2026, 12, 30, 4, 20, 0, tzinfo=timezone.utc), settings=s
        )
        # 11:05 IST -> SESSION_EXPIRED
        run_paper_deadline_tick(
            db, account_uid="PAPER_TG1", as_of_timestamp=datetime(2026, 12, 30, 5, 35, 0, tzinfo=timezone.utc), settings=s
        )
        # Reset status to ACTIVE briefly to also test 14:45 cutoff, 15:15 square-off, 15:30 completion
        sess = db.execute(select(PaperSession).where(PaperSession.account_uid == "PAPER_TG1")).scalar_one()
        sess.status = "ACTIVE"
        sess.expires_at = datetime(2026, 12, 30, 10, 5, 0, tzinfo=timezone.utc)
        db.commit()

        # 14:46 IST -> ENTRY_CUTOFF_REACHED
        run_paper_deadline_tick(
            db, account_uid="PAPER_TG1", as_of_timestamp=datetime(2026, 12, 30, 9, 16, 0, tzinfo=timezone.utc), settings=s
        )
        # 15:16 IST -> MANDATORY_SQUARE_OFF
        run_paper_deadline_tick(
            db, account_uid="PAPER_TG1", as_of_timestamp=datetime(2026, 12, 30, 9, 46, 0, tzinfo=timezone.utc), settings=s
        )
        # 15:31 IST -> SESSION_COMPLETED + ZERO-TRADE DAILY REPORT
        run_paper_deadline_tick(
            db, account_uid="PAPER_TG1", as_of_timestamp=datetime(2026, 12, 30, 10, 1, 0, tzinfo=timezone.utc), settings=s
        )

        rows = list(db.execute(select(PaperNotificationOutbox)).scalars().all())
        ev_types = {r.event_type for r in rows}
        for expected in (
            "PAPER_SESSION_AUTHORIZED",
            "PAPER_SESSION_STARTED",
            "PAPER_ENTRY_WINDOW_OPENED",
            "PAPER_SESSION_EXPIRED",
            "PAPER_ENTRY_CUTOFF_REACHED",
            "PAPER_MANDATORY_SQUARE_OFF",
            "PAPER_SESSION_COMPLETED",
            "PAPER_DAILY_REPORT",
        ):
            assert expected in ev_types, f"Missing {expected}"

        daily_row = next(r for r in rows if r.event_type == "PAPER_DAILY_REPORT")
        assert "[ZERO-TRADE SESSION]" in daily_row.message_text
        assert "Unavailable (0 trades)" in daily_row.message_text
        assert "PAPER TRADE — SIMULATED EXECUTION ONLY" in daily_row.message_text
    finally:
        db.close()


def test_02_risk_limits_feed_noise_control_and_worker_recovery():
    db = TestSessionLocal()
    try:
        _clean_outbox(db)
        _clean_all(db)
        s = _tg_settings(alerts_enabled=True)
        fx = _seed_signal(db, account_uid="PAPER_TG2")
        cfg, _ = load_risk_config()

        # Simulate daily, weekly, and drawdown breach -> atomic risk + kill-switch alerts
        acc = fx["acc"]
        acc.daily_realized_pnl = Decimal("-15000.0000")
        acc.weekly_realized_pnl = Decimal("-30000.0000")
        acc.current_drawdown_pct = Decimal("0.1500")
        _auto_halt_kill_switch_if_breached(db, acc=acc, cfg=cfg, now=ENTRY_NOW, settings=s)
        db.commit()

        ev_types = {r.event_type for r in db.execute(select(PaperNotificationOutbox)).scalars().all()}
        assert {"PAPER_DAILY_LOSS_LIMIT", "PAPER_WEEKLY_LOSS_LIMIT", "PAPER_MAX_DRAWDOWN", "PAPER_KILL_SWITCH_HALT"}.issubset(ev_types)

        # Feed disconnect state-transition noise control (2 consecutive disconnects -> only 1 alert, then recovery -> 1 alert)
        monitor_open_positions(db, account_uid="PAPER_TG2", as_of_timestamp=ENTRY_NOW, feed_connected=False, settings=s)
        monitor_open_positions(db, account_uid="PAPER_TG2", as_of_timestamp=ENTRY_NOW + timedelta(seconds=5), feed_connected=False, settings=s)
        degraded_rows = list(
            db.execute(select(PaperNotificationOutbox).where(PaperNotificationOutbox.event_type == "PAPER_STALE_FEED_OR_DISCONNECT")).scalars().all()
        )
        assert len(degraded_rows) == 1

        monitor_open_positions(db, account_uid="PAPER_TG2", as_of_timestamp=ENTRY_NOW + timedelta(seconds=10), feed_connected=True, settings=s)
        rec_rows = list(
            db.execute(select(PaperNotificationOutbox).where(PaperNotificationOutbox.event_type == "PAPER_FEED_RECOVERED")).scalars().all()
        )
        assert len(rec_rows) == 1
    finally:
        db.close()


def test_03_transactional_atomicity_rollback_and_expired_claim_recovery():
    db = TestSessionLocal()
    try:
        _clean_outbox(db)
        _clean_all(db)
        s = _tg_settings(alerts_enabled=True)
        fx = _seed_signal(db, account_uid="PAPER_TG3")

        # 1. Rollback prevents ghost notification
        enqueue_paper_notification(
            db,
            account_uid="PAPER_TG3",
            event_type="PAPER_ENTRY_FILLED",
            dedup_key="rollback_test_1",
            payload={"contract_symbol": "NSE:NIFTY2710724000CE"},
            as_of_timestamp=ENTRY_NOW,
            settings=s,
            commit=False,
        )
        db.rollback()
        assert db.execute(select(PaperNotificationOutbox).where(PaperNotificationOutbox.dedup_key == "rollback_test_1")).scalar_one_or_none() is None

        # 2. Atomic entry commit writes both fill and outbox with all required fields
        authorize_paper_session(
            db, account_uid="PAPER_TG3", session_date_ist=SESS_DATE,
            operator_id="operator_darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        ent = execute_paper_entry(
            db, account_uid="PAPER_TG3", decision_log_id=fx["ml_log"].id,
            proposal_uid=fx["proposal"].proposal_uid, as_of_timestamp=ENTRY_NOW, settings=s,
        )
        assert ent["executed"] is True
        entry_msg = db.execute(select(PaperNotificationOutbox).where(PaperNotificationOutbox.event_type == "PAPER_ENTRY_FILLED")).scalar_one()
        assert "PAPER TRADE — SIMULATED EXECUTION ONLY" in entry_msg.message_text
        assert "Frozen ML Movement Score:" in entry_msg.message_text
        assert "Available Cash:" in entry_msg.message_text
        assert "IST" in entry_msg.message_text

        # 3. Expired CLAIMED row recovery (crash after delivery / before status persistence)
        entry_msg.status = "CLAIMED"
        entry_msg.claimed_by = "crashed_worker"
        entry_msg.claim_expires_at = ENTRY_NOW - timedelta(seconds=5)
        db.commit()

        sent_texts = []
        ok_notifier = TelegramNotifier(
            settings=s,
            http_client=httpx.Client(
                transport=httpx.MockTransport(lambda req: (sent_texts.append(req.content.decode()), httpx.Response(200, json={"ok": True}))[1])
            ),
        )
        res = dispatch_pending_paper_notifications(db, notifier=ok_notifier, settings=s, as_of_timestamp=ENTRY_NOW)
        assert res["sent"] >= 1
        db.refresh(entry_msg)
        assert entry_msg.status == "SENT"
        assert entry_msg.claimed_by is None
    finally:
        db.close()


def test_04_http_429_priority_backlog_concurrent_dispatchers_and_auto_worker():
    db = TestSessionLocal()
    try:
        _clean_outbox(db)
        s = _tg_settings(alerts_enabled=True)

        # Priority ordering: normal first, critical second -> critical dispatched first
        enqueue_paper_notification(db, account_uid="PAPER_TG4", event_type="PAPER_ENTRY_WINDOW_OPENED", dedup_key="p_norm", payload={}, settings=s)
        enqueue_paper_notification(db, account_uid="PAPER_TG4", event_type="PAPER_KILL_SWITCH_HALT", dedup_key="p_crit", payload={"reason": "test"}, settings=s)

        # HTTP 429 Retry-After handling
        notifier_429 = TelegramNotifier(
            settings=s,
            http_client=httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(429, headers={"Retry-After": "45"}, json={"ok": False}))),
        )
        d_429 = dispatch_pending_paper_notifications(db, notifier=notifier_429, settings=s, limit=1, as_of_timestamp=ENTRY_NOW)
        assert d_429["failed"] == 1
        crit_row = db.execute(select(PaperNotificationOutbox).where(PaperNotificationOutbox.dedup_key == "p_crit")).scalar_one()
        assert crit_row.status == "FAILED_RETRYABLE"
        assert "HTTP_429" in (crit_row.last_error or "")
        assert (crit_row.next_retry_at - ENTRY_NOW).total_seconds() >= 45

        # Backlog cap drops non-critical but preserves critical
        dropped = enqueue_paper_notification(
            db, account_uid="PAPER_TG4", event_type="PAPER_ENTRY_WINDOW_OPENED", dedup_key="overflow_drop",
            payload={}, settings=s, max_pending_backlog=1,
        )
        assert dropped is None
        assert get_outbox_overflow_dropped_count() >= 1
        kept = enqueue_paper_notification(
            db, account_uid="PAPER_TG4", event_type="PAPER_UNRESOLVED_EXPOSURE", dedup_key="overflow_crit",
            payload={"reason": "critical"}, settings=s, max_pending_backlog=1,
        )
        assert kept is not None

        # Concurrent dispatchers never double-deliver same row
        _clean_outbox(db)
        for i in range(4):
            enqueue_paper_notification(db, account_uid="PAPER_TG4", event_type="PAPER_ENTRY_WINDOW_OPENED", dedup_key=f"conc_{i}", payload={"i": i}, settings=s)

        delivered_keys = []

        def _dispatch_worker(idx: int) -> int:
            d = TestSessionLocal()
            try:
                n = TelegramNotifier(
                    settings=s,
                    http_client=httpx.Client(
                        transport=httpx.MockTransport(lambda req: (delivered_keys.append(req.content.decode()), httpx.Response(200, json={"ok": True}))[1])
                    ),
                )
                r = dispatch_pending_paper_notifications(d, notifier=n, settings=s, limit=10, worker_id=f"w_{idx}")
                return r["sent"]
            finally:
                d.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            counts = list(pool.map(_dispatch_worker, [1, 2]))
        assert sum(counts) == 4
        assert len(delivered_keys) == 4

        # Automatic background dispatcher worker lifecycle
        enqueue_paper_notification(db, account_uid="PAPER_TG4", event_type="PAPER_SESSION_STARTED", dedup_key="auto_wkr_1", payload={}, settings=s)
        auto_n = TelegramNotifier(
            settings=s,
            http_client=httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))),
        )
        wkr = PaperOutboxDispatcherWorker(poll_interval_seconds=0.2, batch_size=10)
        assert wkr.start(session_factory=TestSessionLocal, settings=s, notifier=auto_n) is True
        import time
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and wkr.total_sent < 1:
            time.sleep(0.1)
        wkr.stop()
        snap = wkr.metrics_snapshot()
        assert snap["running"] is False
        assert snap["total_sent"] >= 1
    finally:
        db.close()


def test_05_user_friendly_commands_sender_group_auth_and_webhook_dedup(monkeypatch):
    db = TestSessionLocal()
    try:
        s = _tg_settings(alerts_enabled=True, allowed_users=["555001"], rate_limit=3)
        # Unauthorized sender rejected even in allowed chat
        r_bad_user = handle_telegram_command(db, chat_id="99887766", sender_id="999999", text="/help", settings=s)
        assert r_bad_user["authorized"] is False
        # Unauthorized group rejected
        r_bad_grp = handle_telegram_command(db, chat_id="-100999", sender_id="555001", chat_type="supergroup", text="/help", settings=s)
        assert r_bad_grp["authorized"] is False

        for cmd in ("/portfolio", "/positions", "/trades", "/pnl", "/risk", "/session", "/reconciliation", "/help"):
            res = handle_telegram_command(db, chat_id="99887766", sender_id="555001", text=cmd, settings=s)
            assert res["authorized"] is True
            assert len(res["reply"]) <= 3900

        # Webhook secret, duplicate update_id, and rate limiting
        monkeypatch.setattr("app.api.v1.notifications.get_settings", lambda: s)
        mock_n = TelegramNotifier(
            settings=s,
            http_client=httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))),
        )
        monkeypatch.setattr("app.api.v1.notifications.get_telegram_notifier", lambda: mock_n)

        def _override_db():
            d = TestSessionLocal()
            try:
                yield d
            finally:
                d.close()

        app.dependency_overrides[get_db] = _override_db
        try:
            client = TestClient(app)
            uid = 9001001
            bad = client.post("/api/v1/notifications/telegram/webhook", json={"update_id": uid}, headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"})
            assert bad.status_code == 403
            ok1 = client.post(
                "/api/v1/notifications/telegram/webhook",
                json={"update_id": uid, "message": {"chat": {"id": 99887766, "type": "private"}, "from": {"id": 555001}, "text": "/help"}},
                headers={"X-Telegram-Bot-Api-Secret-Token": "whsec_test_12345678"},
            )
            assert ok1.status_code == 200
            assert ok1.json()["authorized"] is True
            dup = client.post(
                "/api/v1/notifications/telegram/webhook",
                json={"update_id": uid, "message": {"chat": {"id": 99887766, "type": "private"}, "from": {"id": 555001}, "text": "/help"}},
                headers={"X-Telegram-Bot-Api-Secret-Token": "whsec_test_12345678"},
            )
            assert dup.status_code == 200
            assert dup.json().get("duplicate_update") is True
        finally:
            app.dependency_overrides.clear()
    finally:
        db.close()
