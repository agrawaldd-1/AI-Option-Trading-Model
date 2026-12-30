import os
from datetime import datetime, timezone

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.services.notifications.telegram import (
    FROZEN_THRESHOLD,
    TELEGRAM_EVENTS,
    TelegramNotifier,
    format_telegram_event,
    handle_telegram_command,
    redact_secrets,
)
from tests.test_phase14_fyers_live import TestSessionLocal


def _test_settings(**overrides) -> Settings:
    defaults = {
        "APP_ENV": "test",
        "SECRET_KEY": "test-secret-key-at-least-32-characters-long",
        "RISK_OPERATOR_API_KEY": "test-operator-key-at-least-24-chars",
        "TELEGRAM_BOT_TOKEN": "123456789:AABBCCDDEEFFGGHHIIJJKKLLMMNNOOPPQQRR",
        "TELEGRAM_CHAT_ID": "999888777",
        "TELEGRAM_ALERTS_ENABLED": True,
        "TELEGRAM_WEBHOOK_SECRET": "wh-secret-12345",
        "TELEGRAM_MAX_RETRIES": 1,
        "TELEGRAM_DEDUP_WINDOW_SEC": 300,
        "TELEGRAM_RATE_LIMIT_PER_MIN": 5,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_secret_redaction_and_all_event_formats():
    s = _test_settings(
        FYERS_SECRET_KEY="fyers-secret-value",
        FYERS_TOKEN_ENCRYPTION_KEY="enc-key-at-least-32-characters-long-xyz",
    )
    raw = (
        f"https://api.telegram.org/bot{s.TELEGRAM_BOT_TOKEN}/sendMessage "
        f"chat={s.TELEGRAM_CHAT_ID} db=postgresql+psycopg://user:supersecret@host/db "
        f"fyers={s.FYERS_SECRET_KEY} enc={s.FYERS_TOKEN_ENCRYPTION_KEY}"
    )
    redacted = redact_secrets(raw, s)
    assert s.TELEGRAM_BOT_TOKEN not in redacted
    assert s.TELEGRAM_CHAT_ID not in redacted
    assert "supersecret" not in redacted
    assert s.FYERS_SECRET_KEY not in redacted
    assert s.FYERS_TOKEN_ENCRYPTION_KEY not in redacted

    assert len(TELEGRAM_EVENTS) == 17
    sig = format_telegram_event(
        "SHADOW_SIGNAL",
        {
            "spot_price": 24550.25,
            "strategy": "ORB",
            "direction": "BUY CE",
            "raw_score": 0.4123,
            "valid_features": 99,
            "data_quality": "VALID",
        },
    )
    assert "NIFTY AI — SHADOW SIGNAL" in sig
    assert "RESEARCH ONLY" in sig
    assert "SHADOW INFERENCE" in sig
    assert "NO PAPER OR REAL ORDER EXECUTED" in sig
    assert str(FROZEN_THRESHOLD) in sig
    assert "99/99" in sig
    assert "Execution: DISABLED" in sig


def test_telegram_dedup_rate_limit_and_failure_isolation():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        return httpx.Response(500, json={"ok": False})

    s = _test_settings(TELEGRAM_RATE_LIMIT_PER_MIN=3, TELEGRAM_DEDUP_WINDOW_SEC=300)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    notifier = TelegramNotifier(settings=s, http_client=client)

    # First send succeeds
    r1 = notifier.send_message("hello", dedup_key="K1")
    assert r1["sent"] is True
    # Duplicate within window is suppressed
    r2 = notifier.send_message("hello", dedup_key="K1")
    assert r2["sent"] is False
    assert r2["reason"] == "SUPPRESSED_DEDUP_OR_RATE_LIMIT"
    assert notifier.suppressed_count == 1

    # Failure isolation: HTTP 500 never raises
    r3 = notifier.send_message("alert 2", dedup_key="K2")
    assert r3["sent"] is False
    assert notifier.failed_count == 1


def test_telegram_authorization_and_readonly_commands():
    s = _test_settings()
    db = TestSessionLocal()
    try:
        unauth = handle_telegram_command(db, chat_id="111111", text="/status", settings=s)
        assert unauth["authorized"] is False

        for cmd in ("/status", "/model", "/market", "/signals", "/health", "/errors", "/report", "/uptime"):
            res = handle_telegram_command(db, chat_id=s.TELEGRAM_CHAT_ID, text=cmd, settings=s)
            assert res["authorized"] is True
            assert res["command"] == cmd
            assert s.TELEGRAM_BOT_TOKEN not in res["reply"]
            assert s.RISK_OPERATOR_API_KEY not in res["reply"]

        # Non-whitelisted trading/shell command is ignored cleanly
        other = handle_telegram_command(db, chat_id=s.TELEGRAM_CHAT_ID, text="/trade buy", settings=s)
        assert "Read-only commands:" in other["reply"]
    finally:
        db.close()


def test_telegram_api_endpoints_auth_and_webhook_secret(monkeypatch):
    s = _test_settings()
    monkeypatch.setattr("app.api.v1.notifications.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    client = TestClient(app)

    # Operator auth required on status & smoke-test
    assert client.get("/api/v1/notifications/telegram/status").status_code == 401
    r_ok = client.get(
        "/api/v1/notifications/telegram/status",
        headers={"X-Risk-Auth-Token": s.RISK_OPERATOR_API_KEY},
    )
    assert r_ok.status_code == 200
    assert "bot_token" not in r_ok.text.lower() or "bot_token_configured" in r_ok.text

    # Webhook secret enforcement
    r_bad_sec = client.post(
        "/api/v1/notifications/telegram/webhook",
        json={"message": {"chat": {"id": int(s.TELEGRAM_CHAT_ID)}, "text": "/status"}},
    )
    assert r_bad_sec.status_code == 403

    r_unauth_chat = client.post(
        "/api/v1/notifications/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": s.TELEGRAM_WEBHOOK_SECRET},
        json={"message": {"chat": {"id": 111222}, "text": "/status"}},
    )
    assert r_unauth_chat.status_code == 200
    assert r_unauth_chat.json()["authorized"] is False

    # Mandatory webhook secret fails closed when unconfigured
    s_no_sec = _test_settings(TELEGRAM_WEBHOOK_SECRET="")
    monkeypatch.setattr("app.api.v1.notifications.get_settings", lambda: s_no_sec)
    r_missing_sec = client.post(
        "/api/v1/notifications/telegram/webhook",
        json={"message": {"chat": {"id": int(s.TELEGRAM_CHAT_ID)}, "text": "/status"}},
    )
    assert r_missing_sec.status_code == 503


def test_logging_redacts_telegram_bot_url_and_quiets_httpx():
    import logging
    from app.core.logging import SensitiveDataRedactionFilter, redact_sensitive_text, setup_logging

    setup_logging("INFO")
    assert logging.getLogger("httpx").level >= logging.WARNING
    assert logging.getLogger("httpcore").level >= logging.WARNING

    raw = 'HTTP Request: POST https://api.telegram.org/bot123456789:AABBCCDDEEFFGGHHIIJJKKLLMMNNOOPPQQRR/sendMessage "HTTP/1.1 200 OK" Authorization: Bearer secret123 postgresql+psycopg://u:pw@db/n'
    redacted = redact_sensitive_text(raw)
    assert "AABBCCDDEEFFGGHHIIJJKKLLMMNNOOPPQQRR" not in redacted
    assert "secret123" not in redacted
    assert "pw@" not in redacted

    rec = logging.LogRecord("httpx", logging.INFO, "", 0, "%s", (raw,), None)
    SensitiveDataRedactionFilter().filter(rec)
    assert "AABBCCDDEEFFGGHHIIJJKKLLMMNNOOPPQQRR" not in rec.getMessage()

    # Exception traceback redaction
    from app.core.logging import RedactingFormatter

    fmt = RedactingFormatter()
    try:
        raise RuntimeError(
            "Request failed for https://api.telegram.org/bot123456789:AABBCCDDEEFFGGHHIIJJKKLLMMNNOOPPQQRR/sendMessage "
            "X-Scheduler-Secret: sched12345678 postgresql://u:dbpass@host/db"
        )
    except RuntimeError as exc:
        import sys

        exc_rec = logging.LogRecord("app.test", logging.ERROR, "", 0, "Unhandled: %s", (exc,), sys.exc_info())
        formatted = fmt.format(exc_rec)
        assert "AABBCCDDEEFFGGHHIIJJKKLLMMNNOOPPQQRR" not in formatted
        assert "sched12345678" not in formatted
        assert "dbpass@" not in formatted
