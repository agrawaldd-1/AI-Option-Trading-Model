import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models.live_data import BrokerTokenSession
from app.services.broker.fyers.authentication import (
    create_fyers_login_url,
    disconnect_fyers,
    exchange_fyers_auth_code,
    get_auth_status,
)
from app.services.broker.fyers.expired_contracts import record_expired_option_checkpoint
from app.services.broker.fyers.token_manager import mask_token
from app.services.broker.fyers.websocket_client import ReadOnlyFyersWSClient
from app.services.live_data.candle_aggregator import LiveCandleAggregator
from app.services.live_data.normalization import normalize_live_event_timestamps
from app.services.live_data.option_recorder import record_live_option_quote
from app.services.live_data.tick_processor import LiveTickProcessor


def test_fyers_order_execution_prohibited_and_oauth_token_lifecycle():
    with pytest.raises(Exception):
        Settings(FYERS_ORDER_EXECUTION_ENABLED=True)

    s = Settings(
        FYERS_CLIENT_ID="TEST_CLIENT",
        FYERS_SECRET_KEY="TEST_SECRET_DO_NOT_LOG",
        FYERS_REDIRECT_URI="https://127.0.0.1:8000/api/v1/broker/auth/callback",
    )

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"s": "ok", "access_token": "eyJ_mock_access_token_value_12345"})

    mock_client = httpx.Client(transport=httpx.MockTransport(_mock_handler))
    db = SessionLocal()
    try:
        login = create_fyers_login_url(db, settings=s)
        assert login["configured"] is True
        assert "generate-authcode" in login["login_url"]

        res = exchange_fyers_auth_code(
            db,
            auth_code="auth_code_123",
            state=login["state"],
            settings=s,
            http_client=mock_client,
        )
        assert res["authenticated"] is True
        assert "TEST_SECRET_DO_NOT_LOG" not in json.dumps(res)
        assert res["access_token_masked"] == mask_token("eyJ_mock_access_token_value_12345")

        # Expired token detection
        sess = db.query(BrokerTokenSession).filter(BrokerTokenSession.state_nonce == login["state"]).first()
        assert sess is not None
        sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        st_exp = get_auth_status(db, s)
        assert st_exp["authenticated"] is False

        # Disconnect revokes sessions
        disc = disconnect_fyers(db)
        assert disc["disconnected"] is True
    finally:
        db.close()


def test_ws_budget_tick_normalization_candle_agg_and_recorder():
    ws = ReadOnlyFyersWSClient()
    with pytest.raises(ValueError):
        ws.validate_subscription_budget([f"SYM_{i}" for i in range(205)])
    assert ws.next_reconnect_delay() == 1.0
    assert ws.next_reconnect_delay() == 2.0
    ws.reset_backoff()
    assert ws.next_reconnect_delay() == 1.0

    # Missing & future exchange timestamp rejected
    assert normalize_live_event_timestamps(exchange_timestamp=None)["valid"] is False
    fut = datetime.now(timezone.utc) + timedelta(minutes=5)
    assert normalize_live_event_timestamps(exchange_timestamp=fut)["reason"] == "FUTURE_EXCHANGE_TIMESTAMP"

    # Duplicate & out-of-order tick handling
    tp = LiveTickProcessor()
    t1 = datetime(2026, 11, 9, 5, 1, tzinfo=timezone.utc)
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1, 24000.0)["accepted"] is True
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1, 24001.0)["reason"] == "DUPLICATE_TICK"
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1 - timedelta(seconds=10), 24002.0)["reason"] == "OUT_OF_ORDER_TICK"

    # Forming vs completed 5m candle aggregation
    agg = LiveCandleAggregator()
    assert agg.add_tick("NSE:NIFTY50-INDEX", t1, 24000.0) is None
    comp = agg.add_tick("NSE:NIFTY50-INDEX", t1 + timedelta(minutes=5), 24020.0)
    assert comp is not None
    assert comp["completed"] is True
    assert comp["open"] == 24000.0

    db = SessionLocal()
    try:
        bad_q = record_live_option_quote(
            db,
            instrument_id=1,
            exchange_timestamp=t1,
            available_at=t1,
            ltp=150.0,
            bid_price=155.0,
            ask_price=150.0,  # inverted bid > ask
            bid_quantity=75,
            ask_quantity=75,
            volume=100,
            open_interest=1000,
        )
        assert bad_q["recorded"] is False

        cp = record_expired_option_checkpoint(
            db, expiry_date=date(2026, 11, 12), symbol="NSE:NIFTY26NOV24000CE", payload_bytes=b"sample", requests_used=1
        )
        assert cp["status"] in ("RECORDED", "QUOTA_EXHAUSTED")
    finally:
        db.close()


def test_broker_live_and_holdout_readiness_endpoints():
    client = TestClient(app)
    assert client.get("/api/v1/broker/status").status_code == 200
    assert client.get("/api/v1/broker/auth/status").status_code == 200
    assert client.get("/api/v1/live/status").status_code == 200
    assert client.get("/api/v1/live/feed-health").status_code == 200
    assert client.get("/api/v1/live/quotes").status_code == 200
    assert client.get("/api/v1/live/options-chain").status_code == 200
    assert client.get("/api/v1/live/data-coverage").status_code == 200
    assert client.get("/api/v1/live/ingestion-jobs").status_code == 200
    assert client.get("/api/v1/ml/holdout-readiness").status_code == 200

    # Protected endpoints reject unauthenticated calls
    assert client.post("/api/v1/live/ingestion/start", json={}).status_code == 401
    op_key = get_settings().RISK_OPERATOR_API_KEY
    res = client.post("/api/v1/live/historical-sync", headers={"X-Risk-Auth-Token": op_key})
    assert res.status_code == 200
    assert res.json()["execution_authorized"] is False
