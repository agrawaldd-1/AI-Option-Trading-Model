import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models.instrument import Instrument
from app.models.live_data import BrokerTokenSession, DataGapRecord, LiveIngestionJob
from app.models.market_candle import MarketCandle
from app.services.broker.fyers.authentication import (
    create_fyers_login_url,
    disconnect_fyers,
    exchange_fyers_auth_code,
    get_auth_status,
    verify_fyers_connectivity,
)
from app.services.broker.fyers.client import get_fyers_client
from app.services.broker.fyers.configuration import assert_read_only_endpoint
from app.services.broker.fyers.expired_contracts import (
    ingest_expired_options_with_quota,
    record_expired_option_checkpoint,
)
from app.services.broker.fyers.token_manager import get_active_access_token, mask_token
from app.services.broker.fyers.websocket_client import ReadOnlyFyersWSClient
from app.services.live_data.candle_aggregator import (
    LiveCandleAggregator,
    aggregate_higher_timeframes_from_5m,
)
from app.services.live_data.feature_updates import (
    ONLINE_FEATURE_SOURCE_IDENTITY,
    compute_incremental_live_features,
)
from app.services.live_data.gap_recovery import detect_and_record_gaps, recover_gaps_from_provider
from app.services.live_data.ingestion import (
    process_queued_ticks,
    start_live_ingestion_job,
    stop_live_ingestion_jobs,
    trigger_historical_catchup_sync,
)
from app.services.live_data.normalization import normalize_live_event_timestamps
from app.services.live_data.option_recorder import record_live_option_quote
from app.services.live_data.shadow_inference import run_shadow_ml_inference
from app.services.live_data.strategy_updates import (
    ONLINE_STRATEGY_DATASET_IDENTITY,
    evaluate_live_strategy_on_completed_candle,
)
from app.services.live_data.tick_processor import LiveTickProcessor


def test_fyers_order_execution_prohibited_and_oauth_token_lifecycle():
    with pytest.raises(Exception):
        Settings(FYERS_ORDER_EXECUTION_ENABLED=True)

    with pytest.raises(PermissionError):
        assert_read_only_endpoint("POST", "https://api-t1.fyers.in/api/v3/orders")
    with pytest.raises(PermissionError):
        assert_read_only_endpoint("GET", "https://api-t1.fyers.in/api/v3/positions")

    s = Settings(
        FYERS_CLIENT_ID="TEST_CLIENT",
        FYERS_SECRET_KEY="TEST_SECRET_DO_NOT_LOG",
        FYERS_REDIRECT_URI="https://127.0.0.1:8000/api/v1/broker/auth/callback",
    )

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/validate-authcode"):
            return httpx.Response(200, json={"s": "ok", "access_token": "eyJ_mock_access_token_value_12345"})
        if request.url.path.endswith("/profile"):
            auth_hdr = request.headers.get("Authorization", "")
            assert auth_hdr == "TEST_CLIENT:eyJ_mock_access_token_value_12345"
            return httpx.Response(200, json={"s": "ok", "data": {"name": "Test User", "fy_id": "FY001"}})
        if request.url.path.endswith("/quotes"):
            return httpx.Response(
                200,
                json={"s": "ok", "d": [{"n": "NSE:NIFTY50-INDEX", "v": {"lp": 24010.5, "tt": 1794200400}}]},
            )
        return httpx.Response(404, json={"s": "error", "message": "not found"})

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
        assert "eyJ_mock_access_token_value_12345" not in json.dumps(res)
        assert res["access_token_masked"] == mask_token("eyJ_mock_access_token_value_12345")

        # State replay must fail (single-use atomic consumption)
        with pytest.raises(ValueError, match="INVALID_OR_EXPIRED_OAUTH_STATE"):
            exchange_fyers_auth_code(
                db,
                auth_code="auth_code_123",
                state=login["state"],
                settings=s,
                http_client=mock_client,
            )

        # Active decrypted token shared with REST client + connectivity verified
        assert get_active_access_token(db, settings=s) == "eyJ_mock_access_token_value_12345"
        v_res = verify_fyers_connectivity(db, settings=s, http_client=mock_client)
        assert v_res["connectivity_verified"] is True

        st_ok = get_auth_status(db, s)
        assert st_ok["credentials_configured"] is True
        assert st_ok["token_present"] is True
        assert st_ok["authenticated"] is True
        assert st_ok["connectivity_verified"] is True

        provider = get_fyers_client(db=db, http_client=mock_client, settings=s)
        q_res = provider.get_quotes(["NSE:NIFTY50-INDEX"])
        assert len(q_res.items) == 1
        assert float(q_res.items[0].ltp) == 24010.5

        # Expired OAuth state rejected
        exp_login = create_fyers_login_url(db, settings=s, state_ttl_minutes=-1)
        with pytest.raises(ValueError, match="INVALID_OR_EXPIRED_OAUTH_STATE"):
            exchange_fyers_auth_code(
                db,
                auth_code="auth_code_456",
                state=exp_login["state"],
                settings=s,
                http_client=mock_client,
            )

        # Expired token detection
        sess = db.query(BrokerTokenSession).filter(BrokerTokenSession.state_nonce == login["state"]).first()
        assert sess is not None
        sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        st_exp = get_auth_status(db, s)
        assert st_exp["authenticated"] is False

        # Disconnect revokes sessions & clears encrypted token
        disc = disconnect_fyers(db)
        assert disc["disconnected"] is True
        assert get_active_access_token(db, settings=s) is None
    finally:
        db.close()


def test_ws_budget_tick_normalization_candle_agg_and_recorder():
    ws = ReadOnlyFyersWSClient(max_queue_size=2)
    with pytest.raises(ValueError):
        ws.validate_subscription_budget([f"SYM_{i}" for i in range(205)])
    assert ws.next_reconnect_delay() == 1.0
    assert ws.next_reconnect_delay() == 2.0
    ws.reset_backoff()
    assert ws.next_reconnect_delay() == 1.0

    # Queue overflow accounting
    assert ws.enqueue_tick({"a": 1}) is True
    assert ws.enqueue_tick({"a": 2}) is True
    assert ws.enqueue_tick({"a": 3}) is False
    assert ws.overflow_count == 1
    assert ws.record_subscription_ack({"s": "ok", "symbols": ["NSE:NIFTY50-INDEX"]}) is True

    # Missing & future exchange timestamp rejected
    assert normalize_live_event_timestamps(exchange_timestamp=None)["valid"] is False
    fut = datetime.now(timezone.utc) + timedelta(minutes=5)
    assert normalize_live_event_timestamps(exchange_timestamp=fut)["reason"] == "FUTURE_EXCHANGE_TIMESTAMP"

    # Duplicate, conflicting, cumulative volume, and out-of-order tick handling
    tp = LiveTickProcessor()
    t1 = datetime(2026, 11, 9, 5, 1, tzinfo=timezone.utc)
    r1 = tp.process_tick("NSE:NIFTY50-INDEX", t1, 24000.0, received_at=t1, cumulative_volume=100)
    assert r1["accepted"] is True
    assert r1["delta_volume"] == 100
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1, 24000.0, received_at=t1)["reason"] == "DUPLICATE_TICK"
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1, 24001.0, received_at=t1)["reason"] == "CONFLICTING_TICK"
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1 - timedelta(seconds=10), 24002.0, received_at=t1)["reason"] == "OUT_OF_ORDER_TICK"

    # Out-of-session tick rejected
    off_hrs = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)  # 17:30 IST
    assert tp.process_tick("NSE:NIFTY50-INDEX", off_hrs, 24000.0, received_at=off_hrs)["reason"] == "OUTSIDE_NSE_TRADING_SESSION"

    # Forming vs completed 5m candle aggregation + 15m/1h/1d rollup
    agg = LiveCandleAggregator()
    assert agg.add_tick("NSE:NIFTY50-INDEX", t1, 24000.0, volume=100, received_at=t1) is None
    t2 = t1 + timedelta(minutes=5)
    comp = agg.add_tick("NSE:NIFTY50-INDEX", t2, 24020.0, volume=50, received_at=t2)
    assert comp is not None
    assert comp["completed"] is True
    assert comp["open"] == 24000.0
    assert len(aggregate_higher_timeframes_from_5m(agg.completed, "15m")) == 1
    assert len(aggregate_higher_timeframes_from_5m(agg.completed, "1h")) == 1
    assert len(aggregate_higher_timeframes_from_5m(agg.completed, "1d")) == 1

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

        stale_q = record_live_option_quote(
            db,
            instrument_id=1,
            exchange_timestamp=t1,
            available_at=t1 + timedelta(minutes=5),
            received_at=t1 + timedelta(minutes=5),
            ltp=150.0,
            bid_price=149.0,
            ask_price=151.0,
            bid_quantity=75,
            ask_quantity=75,
            volume=100,
            open_interest=1000,
        )
        assert stale_q["reason"] == "STALE_OPTION_QUOTE"

        cp = record_expired_option_checkpoint(
            db, expiry_date=date(2026, 11, 12), symbol="NSE:NIFTY26NOV24000CE", payload_bytes=b"sample", requests_used=1
        )
        assert cp["status"] in ("RECORDED", "QUOTA_EXHAUSTED")
    finally:
        db.close()


def test_worker_lifecycle_historical_sync_gaps_and_research_pipeline():
    s = Settings(
        FYERS_CLIENT_ID="TEST_CLIENT",
        FYERS_SECRET_KEY="TEST_SECRET",
        FYERS_REDIRECT_URI="https://127.0.0.1:8000/api/v1/broker/auth/callback",
        FYERS_DATA_ENABLED=True,
    )

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/validate-authcode"):
            return httpx.Response(200, json={"s": "ok", "access_token": "MOCK_TOK_ABC12345"})
        if request.url.path.endswith("/history"):
            return httpx.Response(
                200,
                json={
                    "s": "ok",
                    "candles": [[1794200400, 24000.0, 24020.0, 23990.0, 24010.0, 1200]],
                },
            )
        if request.url.path.endswith("/expired-options/contracts"):
            return httpx.Response(
                200,
                json={
                    "s": "ok",
                    "data": {
                        "contracts": [
                            {
                                "symbol": "NSE:NIFTY26NOV24000CE",
                                "option_type": "CE",
                                "strike_price": 24000,
                                "expiry": "2026-11-12",
                                "lot_size": 75,
                            }
                        ]
                    },
                },
            )
        if request.url.path.endswith("/expired-options/history"):
            return httpx.Response(
                200,
                json={"s": "ok", "candles": [[1794200400, 120.0, 125.0, 118.0, 122.0, 500, 10000]]},
            )
        return httpx.Response(200, json={"s": "ok"})

    mock_client = httpx.Client(transport=httpx.MockTransport(_mock_handler))
    db = SessionLocal()
    try:
        # Authenticate via OAuth so worker uses the active encrypted session
        login = create_fyers_login_url(db, settings=s)
        exchange_fyers_auth_code(db, auth_code="worker_code", state=login["state"], settings=s, http_client=mock_client)

        # Ensure clean state for worker start/concurrent protection/stop
        stop_live_ingestion_jobs(db)
        start1 = start_live_ingestion_job(db, symbols=["NSE:NIFTY50-INDEX"], settings=s, spawn_worker=False)
        assert start1["started"] is True
        start2 = start_live_ingestion_job(db, symbols=["NSE:NIFTY50-INDEX"], settings=s, spawn_worker=False)
        assert start2["started"] is False
        assert start2["status"] == "ALREADY_RUNNING"

        ws = ReadOnlyFyersWSClient(max_queue_size=10, settings=s)
        t1 = datetime(2026, 11, 9, 5, 1, tzinfo=timezone.utc)
        t2 = t1 + timedelta(minutes=5)
        ws.enqueue_tick({"symbol": "NSE:NIFTY50-INDEX", "exchange_timestamp": t1, "received_at": t1, "ltp": 24000.0, "volume": 10})
        ws.enqueue_tick({"symbol": "NSE:NIFTY50-INDEX", "exchange_timestamp": t2, "received_at": t2, "ltp": 24015.0, "volume": 25})
        proc_res = process_queued_ticks(
            db,
            job_uid=start1["job_uid"],
            ws_client=ws,
            tick_proc=LiveTickProcessor(),
            agg=LiveCandleAggregator(),
        )
        assert proc_res["events"] == 2
        stop_res = stop_live_ingestion_jobs(db)
        assert stop_res["stopped"] is True

        # Historical catch-up sync via mocked transport
        sync_res = trigger_historical_catchup_sync(
            db,
            symbols=["NSE:NIFTY50-INDEX"],
            start_date=date(2026, 11, 9),
            end_date=date(2026, 11, 9),
            settings=s,
            http_client=mock_client,
        )
        assert sync_res["status"] == "COMPLETED"

        # Gap detection & recovery
        gaps = detect_and_record_gaps(
            db,
            instrument_symbol="NSE:NIFTY50-INDEX",
            timeframe="5m",
            timestamps=[
                datetime(2026, 11, 9, 4, 55, tzinfo=timezone.utc),
                datetime(2026, 11, 9, 5, 10, tzinfo=timezone.utc),
            ],
        )
        assert len(gaps) == 1
        rec_res = recover_gaps_from_provider(
            db, provider=get_fyers_client(db=db, http_client=mock_client, settings=s)
        )
        assert rec_res["checked"] >= 1

        # Expired options ingestion (persists to MarketCandle, never OptionQuote)
        exp_res = ingest_expired_options_with_quota(
            db,
            provider=get_fyers_client(db=db, http_client=mock_client, settings=s),
            underlying="NIFTY",
            expiry_date=date(2026, 11, 12),
            max_contracts=1,
        )
        assert exp_res["status"] in ("COMPLETED", "QUOTA_EXHAUSTED")

        # Live research pipeline: isolated identities + fail-closed when stale
        feat_res = compute_incremental_live_features(db, max_staleness_seconds=1.0)
        assert feat_res["dataset_identity"] == ONLINE_FEATURE_SOURCE_IDENTITY
        assert feat_res["status"] in ("STALE", "FAILED_CLOSED", "UNAVAILABLE")

        strat_res = evaluate_live_strategy_on_completed_candle(db)
        assert strat_res["dataset_identity"] == ONLINE_STRATEGY_DATASET_IDENTITY
        assert strat_res["execution_authorized"] is False

        ml_res = run_shadow_ml_inference(db)
        assert ml_res.get("execution_authorized", False) is False
    finally:
        db.close()


def test_broker_live_and_holdout_readiness_endpoints():
    client = TestClient(app)
    b_res = client.get("/api/v1/broker/status")
    assert b_res.status_code == 200
    assert "credentials_configured" in b_res.json()
    assert "connectivity_verified" in b_res.json()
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
    assert client.post("/api/v1/broker/verify-connectivity").status_code == 401
    op_key = get_settings().RISK_OPERATOR_API_KEY
    res = client.post("/api/v1/live/historical-sync", headers={"X-Risk-Auth-Token": op_key})
    assert res.status_code == 200
    assert res.json()["execution_authorized"] is False
