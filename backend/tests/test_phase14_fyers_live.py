import json
import os
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import redact_sensitive_text
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models.instrument import Instrument
from app.models.live_data import BrokerTokenSession
from app.models.options_analysis import OptionQuote
from app.models.strategies import StrategyDecisionLedger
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
from app.services.broker.fyers.token_manager import (
    get_active_access_token,
    mask_token,
    store_authenticated_token,
)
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

TEST_FERNET_KEY = Fernet.generate_key().decode("ascii")


def _get_isolated_test_session_factory():
    """
    Use dedicated `nifty_options_test` database locally (no fallback to operational
    `nifty_options_ai`), or ephemeral CI Postgres when running under GitHub Actions.
    """
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return SessionLocal
    base_url = get_settings().DATABASE_URL
    if base_url.endswith("/nifty_options_ai"):
        test_url = base_url.rsplit("/", 1)[0] + "/nifty_options_test"
    else:
        test_url = base_url
    try:
        eng = create_engine(test_url, pool_pre_ping=True)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        s = factory()
        if s.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first() is None:
            s.add(
                Instrument(
                    provider="fyers",
                    provider_instrument_id="NSE:NIFTY50-INDEX",
                    exchange="NSE",
                    underlying="NIFTY",
                    symbol="NSE:NIFTY50-INDEX",
                    instrument_type="INDEX",
                    metadata_source="test_seed",
                )
            )
            s.commit()
        s.close()
        return factory
    except Exception as exc:
        raise RuntimeError(f"ISOLATED_TEST_DB_REQUIRED:{exc}") from exc


TestSessionLocal = _get_isolated_test_session_factory()


def test_fyers_order_execution_prohibited_and_oauth_token_lifecycle():
    with pytest.raises(Exception):
        Settings(FYERS_ORDER_EXECUTION_ENABLED=True)

    with pytest.raises(PermissionError):
        assert_read_only_endpoint("POST", "https://api-t1.fyers.in/api/v3/orders")
    with pytest.raises(PermissionError):
        assert_read_only_endpoint("GET", "https://api-t1.fyers.in/api/v3/positions")

    raw_log = "GET /api/v1/broker/auth/callback?auth_code=secret_code&state=secret_state Authorization: Bearer abc"
    redacted = redact_sensitive_text(raw_log)
    assert "secret_code" not in redacted
    assert "secret_state" not in redacted
    assert "Bearer abc" not in redacted

    insecure_s = Settings(
        FYERS_CLIENT_ID="TEST_CLIENT",
        FYERS_SECRET_KEY="TEST_SECRET_DO_NOT_LOG",
        FYERS_REDIRECT_URI="http://127.0.0.1:8001/api/v1/broker/auth/callback",
        FYERS_TOKEN_ENCRYPTION_KEY="",
    )
    s = Settings(
        FYERS_CLIENT_ID="TEST_CLIENT",
        FYERS_SECRET_KEY="TEST_SECRET_DO_NOT_LOG",
        FYERS_REDIRECT_URI="http://127.0.0.1:8001/api/v1/broker/auth/callback",
        FYERS_TOKEN_ENCRYPTION_KEY=TEST_FERNET_KEY,
    )

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/validate-authcode"):
            return httpx.Response(200, json={"s": "ok", "access_token": "eyJ_mock_access_token_value_12345"})
        if request.url.path.endswith("/profile"):
            assert request.headers.get("Authorization", "") == "TEST_CLIENT:eyJ_mock_access_token_value_12345"
            return httpx.Response(200, json={"s": "ok", "data": {"name": "Test User", "fy_id": "FY001"}})
        if request.url.path.endswith("/quotes"):
            return httpx.Response(
                200,
                json={"s": "ok", "d": [{"n": "NSE:NIFTY50-INDEX", "v": {"lp": 24010.5, "tt": 1794200400}}]},
            )
        return httpx.Response(404, json={"s": "error", "message": "not found"})

    mock_client = httpx.Client(transport=httpx.MockTransport(_mock_handler))
    db = TestSessionLocal()
    try:
        login_bad = create_fyers_login_url(db, settings=insecure_s)
        with pytest.raises(ValueError, match="INSECURE_OR_MISSING_FYERS_TOKEN_ENCRYPTION_KEY"):
            exchange_fyers_auth_code(
                db, auth_code="auth_code_123", state=login_bad["state"], settings=insecure_s, http_client=mock_client
            )

        login = create_fyers_login_url(db, settings=s)
        assert login["configured"] is True

        res = exchange_fyers_auth_code(
            db, auth_code="auth_code_123", state=login["state"], settings=s, http_client=mock_client
        )
        assert res["authenticated"] is True
        assert "TEST_SECRET_DO_NOT_LOG" not in json.dumps(res)
        assert "eyJ_mock_access_token_value_12345" not in json.dumps(res)
        assert res["access_token_masked"] == mask_token("eyJ_mock_access_token_value_12345")

        with pytest.raises(ValueError, match="INVALID_OR_EXPIRED_OAUTH_STATE"):
            exchange_fyers_auth_code(
                db, auth_code="auth_code_123", state=login["state"], settings=s, http_client=mock_client
            )

        race_login = create_fyers_login_url(db, settings=s)
        disconnect_fyers(db)
        with pytest.raises(ValueError, match="SESSION_REVOKED_DURING_AUTH"):
            store_authenticated_token(db, state_nonce=race_login["state"], access_token="should_not_activate", settings=s)

        login2 = create_fyers_login_url(db, settings=s)
        exchange_fyers_auth_code(
            db, auth_code="auth_code_789", state=login2["state"], settings=s, http_client=mock_client
        )
        assert get_active_access_token(db, settings=s) == "eyJ_mock_access_token_value_12345"
        assert verify_fyers_connectivity(db, settings=s, http_client=mock_client)["connectivity_verified"] is True

        st_ok = get_auth_status(db, s)
        assert st_ok["credentials_configured"] is True
        assert st_ok["token_present"] is True
        assert st_ok["authenticated"] is True
        assert st_ok["connectivity_verified"] is True

        provider = get_fyers_client(db=db, http_client=mock_client, settings=s)
        q_res = provider.get_quotes(["NSE:NIFTY50-INDEX"])
        assert len(q_res.items) == 1 and float(q_res.items[0].ltp) == 24010.5

        exp_login = create_fyers_login_url(db, settings=s, state_ttl_minutes=-1)
        with pytest.raises(ValueError, match="INVALID_OR_EXPIRED_OAUTH_STATE"):
            exchange_fyers_auth_code(
                db, auth_code="auth_code_456", state=exp_login["state"], settings=s, http_client=mock_client
            )

        sess = db.query(BrokerTokenSession).filter(BrokerTokenSession.state_nonce == login2["state"]).first()
        assert sess is not None
        sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        assert get_auth_status(db, s)["authenticated"] is False

        assert disconnect_fyers(db)["disconnected"] is True
        assert get_active_access_token(db, settings=s) is None
    finally:
        db.close()


def test_ws_budget_same_second_ticks_candle_boundaries_and_gaps():
    ws = ReadOnlyFyersWSClient(max_queue_size=2)
    with pytest.raises(ValueError):
        ws.validate_subscription_budget([f"SYM_{i}" for i in range(205)])
    assert ws.next_reconnect_delay() == 1.0
    assert ws.next_reconnect_delay() == 2.0
    ws.reset_backoff()
    assert ws.next_reconnect_delay() == 1.0

    # SDK callback bridge handles cn, ful, sub acks and tick normalization
    assert ws.bridge_sdk_message({"type": "cn", "s": "ok"}) is True
    assert ws.bridge_sdk_message({"type": "ful", "s": "ok"}) is True
    assert ws.bridge_sdk_message({"type": "sub", "s": "ok"}) is True
    assert ws.auth_acknowledged and ws.full_mode_acknowledged and ws.subscription_acknowledged

    raw_ws_msg = json.dumps(
        {
            "symbol": "NSE:NIFTY50-INDEX",
            "exch_feed_time": 1794200460,
            "ltp": 24005.0,
            "vol_traded_today": 1000,
        }
    )
    assert ws.decode_and_enqueue(raw_ws_msg) is True
    assert ws.decode_and_enqueue(raw_ws_msg) is True
    assert ws.decode_and_enqueue(raw_ws_msg) is False
    assert ws.overflow_count == 1
    popped = ws.pop_tick()
    assert popped is not None and popped["bid_price"] is None

    # Sub-second clock discrepancy (-0.45s) accepted with causal available_at >= received_at
    ex_sub = datetime(2026, 11, 9, 4, 1, 1, tzinfo=timezone.utc)
    rec_sub = datetime(2026, 11, 9, 4, 1, 0, 550000, tzinfo=timezone.utc)
    ts_sub = normalize_live_event_timestamps(exchange_timestamp=ex_sub, received_at=rec_sub)
    assert ts_sub["valid"] is True
    assert ts_sub["available_at"] == ex_sub

    assert normalize_live_event_timestamps(exchange_timestamp=None)["valid"] is False
    fut = datetime.now(timezone.utc) + timedelta(minutes=5)
    assert normalize_live_event_timestamps(exchange_timestamp=fut)["reason"] == "FUTURE_EXCHANGE_TIMESTAMP"

    # Regression: legitimate same-second ticks with distinct LTP/volume MUST be accepted; exact duplicate dropped
    tp = LiveTickProcessor()
    t1 = datetime(2026, 11, 9, 4, 1, tzinfo=timezone.utc)  # 09:31 IST
    r1 = tp.process_tick("NSE:NIFTY50-INDEX", t1, 24000.0, received_at=t1, cumulative_volume=50000)
    assert r1["accepted"] is True
    assert r1["delta_volume"] == 0  # first tick initializes baseline without dumping prior volume
    assert r1["local_sequence"] == 1

    r2 = tp.process_tick("NSE:NIFTY50-INDEX", t1, 24001.5, received_at=t1, cumulative_volume=50120)
    assert r2["accepted"] is True
    assert r2["delta_volume"] == 120
    assert r2["local_sequence"] == 2

    # Exact duplicate dropped
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1, 24001.5, received_at=t1, cumulative_volume=50120)["reason"] == "DUPLICATE_TICK"
    # Out-of-order rejected
    assert tp.process_tick("NSE:NIFTY50-INDEX", t1 - timedelta(seconds=10), 24002.0, received_at=t1)["reason"] == "OUT_OF_ORDER_TICK"

    # Session rollover resets cumulative volume baseline
    next_day = datetime(2026, 11, 11, 3, 46, tzinfo=timezone.utc)
    r_roll = tp.process_tick("NSE:NIFTY50-INDEX", next_day, 24100.0, received_at=next_day, cumulative_volume=1000)
    assert r_roll["accepted"] is True and r_roll["delta_volume"] == 0

    # 15:30:00 IST boundary does NOT create an extra 15:30 5m candle
    agg = LiveCandleAggregator(enforce_mid_interval_guard=False)
    t_1530 = datetime(2026, 11, 9, 10, 0, 0, tzinfo=timezone.utc)  # 15:30:00 IST
    agg.add_tick("NSE:NIFTY50-INDEX", t_1530, 24050.0, volume=10, received_at=t_1530)
    assert agg.forming["NSE:NIFTY50-INDEX"]["timestamp"] == datetime(2026, 11, 9, 9, 55, 0, tzinfo=timezone.utc)  # 15:25 IST

    # Mid-interval subscription start marks first forming bar PARTIAL_MID_INTERVAL (not VALID)
    agg_mid = LiveCandleAggregator(enforce_mid_interval_guard=True)
    t_mid = datetime(2026, 11, 9, 4, 2, 30, tzinfo=timezone.utc)  # 09:32:30 IST (2m30s into 09:30 bar)
    agg_mid.add_tick("NSE:NIFTY50-INDEX", t_mid, 24000.0, volume=10, received_at=t_mid)
    mid_bar = agg_mid.add_tick("NSE:NIFTY50-INDEX", t_mid + timedelta(minutes=5), 24010.0, volume=10, received_at=t_mid + timedelta(minutes=5))
    assert mid_bar is not None
    assert mid_bar["completed"] is False
    assert mid_bar["quality_status"] == "PARTIAL_MID_INTERVAL"

    # Disconnected interval marks overlapping 5m bar PARTIAL_GAP and excludes from VALID
    agg_gap = LiveCandleAggregator()
    g_t1 = datetime(2026, 11, 9, 4, 1, tzinfo=timezone.utc)
    agg_gap.mark_interval_disconnected("NSE:NIFTY50-INDEX", g_t1, g_t1 + timedelta(minutes=2))
    agg_gap.add_tick("NSE:NIFTY50-INDEX", g_t1, 24000.0, volume=10, received_at=g_t1)
    bar_gap = agg_gap.add_tick("NSE:NIFTY50-INDEX", g_t1 + timedelta(minutes=5), 24010.0, volume=10, received_at=g_t1 + timedelta(minutes=5))
    assert bar_gap is not None
    assert bar_gap["completed"] is False
    assert bar_gap["quality_status"] == "PARTIAL_GAP"

    # HTF aggregation: 1 single 5m bar MUST NOT complete 15m/1h/1d; 3 consecutive 5m bars complete 15m & 15:15 1h
    t_b1 = datetime(2026, 11, 9, 9, 45, tzinfo=timezone.utc)  # 15:15 IST
    bars_3 = [
        {
            "symbol": "NSE:NIFTY50-INDEX",
            "timeframe": "5m",
            "timestamp": t_b1 + timedelta(minutes=5 * i),
            "available_at": t_b1 + timedelta(minutes=5 * (i + 1)),
            "open": 24000.0 + i,
            "high": 24010.0 + i,
            "low": 23995.0,
            "close": 24005.0 + i,
            "volume": 100,
            "completed": True,
            "quality_status": "VALID",
        }
        for i in range(3)
    ]
    assert len(aggregate_higher_timeframes_from_5m(bars_3[:1], "15m")) == 0
    assert len(aggregate_higher_timeframes_from_5m(bars_3, "15m")) == 1
    assert len(aggregate_higher_timeframes_from_5m(bars_3, "1h")) == 1
    assert len(aggregate_higher_timeframes_from_5m(bars_3, "1d")) == 0

    db = TestSessionLocal()
    try:
        # Ensure an option instrument exists in test DB for same-second OptionQuote persistence test
        opt_inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY26NOV24000CE").first()
        if opt_inst is None:
            opt_inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:NIFTY26NOV24000CE",
                exchange="NSE",
                underlying="NIFTY",
                symbol="NSE:NIFTY26NOV24000CE",
                instrument_type="OPTION",
                option_type="CE",
                strike_price=24000,
                expiry_date=date(2026, 11, 12),
                lot_size=75,
                metadata_source="test_seed",
            )
            db.add(opt_inst)
            db.commit()
            db.refresh(opt_inst)

        bad_q = record_live_option_quote(
            db,
            instrument_id=opt_inst.id,
            exchange_timestamp=t1,
            available_at=t1,
            ltp=150.0,
            bid_price=155.0,
            ask_price=150.0,
            bid_quantity=75,
            ask_quantity=75,
            volume=100,
            open_interest=1000,
        )
        assert bad_q["recorded"] is False

        # Clean any prior test quotes for this timestamp so test is repeatable
        db.query(OptionQuote).filter(OptionQuote.instrument_id == opt_inst.id, OptionQuote.exchange_timestamp == t1).delete()
        db.commit()

        # Two distinct genuine same-second option quotes MUST BOTH persist; exact replay deduplicated
        q1 = record_live_option_quote(
            db,
            instrument_id=opt_inst.id,
            exchange_timestamp=t1,
            available_at=t1,
            ltp=150.0,
            bid_price=149.5,
            ask_price=150.5,
            bid_quantity=75,
            ask_quantity=75,
            volume=100,
            open_interest=1000,
            local_sequence=1,
        )
        q2 = record_live_option_quote(
            db,
            instrument_id=opt_inst.id,
            exchange_timestamp=t1,
            available_at=t1,
            ltp=151.0,
            bid_price=150.5,
            ask_price=151.5,
            bid_quantity=150,
            ask_quantity=75,
            volume=175,
            open_interest=1000,
            local_sequence=2,
        )
        q2_dup = record_live_option_quote(
            db,
            instrument_id=opt_inst.id,
            exchange_timestamp=t1,
            available_at=t1,
            ltp=151.0,
            bid_price=150.5,
            ask_price=151.5,
            bid_quantity=150,
            ask_quantity=75,
            volume=175,
            open_interest=1000,
            local_sequence=3,
        )
        assert q1["recorded"] is True and q1["inserted"] is True
        assert q2["recorded"] is True and q2["inserted"] is True
        assert q2_dup["recorded"] is True and q2_dup["duplicate"] is True and q2_dup["inserted"] is False

        cp = record_expired_option_checkpoint(
            db, expiry_date=date(2026, 11, 12), symbol="NSE:NIFTY26NOV24000CE", payload_bytes=b"sample", requests_used=1
        )
        assert cp["status"] in ("RECORDED", "QUOTA_EXHAUSTED")
    finally:
        db.close()


def test_worker_lifecycle_historical_sync_gaps_and_safety_locked_pipeline():
    s = Settings(
        FYERS_CLIENT_ID="TEST_CLIENT",
        FYERS_SECRET_KEY="TEST_SECRET",
        FYERS_REDIRECT_URI="http://127.0.0.1:8001/api/v1/broker/auth/callback",
        FYERS_TOKEN_ENCRYPTION_KEY=TEST_FERNET_KEY,
        FYERS_DATA_ENABLED=True,
    )

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/validate-authcode"):
            return httpx.Response(200, json={"s": "ok", "access_token": "MOCK_TOK_ABC12345"})
        if request.url.path.endswith("/history"):
            return httpx.Response(
                200,
                json={"s": "ok", "candles": [[1794200400, 24000.0, 24020.0, 23990.0, 24010.0, 1200]]},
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
    db = TestSessionLocal()
    try:
        if db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first() is None:
            db.add(
                Instrument(
                    provider="fyers",
                    provider_instrument_id="NSE:NIFTY50-INDEX",
                    exchange="NSE",
                    underlying="NIFTY",
                    symbol="NSE:NIFTY50-INDEX",
                    instrument_type="INDEX",
                    metadata_source="test_seed",
                )
            )
            db.commit()

        login = create_fyers_login_url(db, settings=s)
        exchange_fyers_auth_code(db, auth_code="worker_code", state=login["state"], settings=s, http_client=mock_client)

        stop_live_ingestion_jobs(db)
        start1 = start_live_ingestion_job(db, symbols=["NSE:NIFTY50-INDEX"], settings=s, spawn_worker=False)
        assert start1["started"] is True
        start2 = start_live_ingestion_job(db, symbols=["NSE:NIFTY50-INDEX"], settings=s, spawn_worker=False)
        assert start2["started"] is False and start2["status"] == "ALREADY_RUNNING"

        ws = ReadOnlyFyersWSClient(max_queue_size=10, settings=s)
        t1 = datetime(2026, 11, 9, 5, 1, tzinfo=timezone.utc)
        t2 = t1 + timedelta(minutes=5)
        ws.decode_and_enqueue(json.dumps({"symbol": "NSE:NIFTY50-INDEX", "exch_feed_time": int(t1.timestamp()), "ltp": 24000.0, "vol_traded_today": 10}))
        ws.decode_and_enqueue(json.dumps({"symbol": "NSE:NIFTY50-INDEX", "exch_feed_time": int(t2.timestamp()), "ltp": 24015.0, "vol_traded_today": 25}))
        proc_res = process_queued_ticks(
            db,
            job_uid=start1["job_uid"],
            ws_client=ws,
            tick_proc=LiveTickProcessor(),
            agg=LiveCandleAggregator(),
        )
        assert proc_res["events"] == 2
        assert stop_live_ingestion_jobs(db)["stopped"] is True

        sync_res = trigger_historical_catchup_sync(
            db,
            symbols=["NSE:NIFTY50-INDEX"],
            start_date=date(2026, 11, 9),
            end_date=date(2026, 11, 9),
            settings=s,
            http_client=mock_client,
        )
        assert sync_res["status"] == "COMPLETED"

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
        rec_res = recover_gaps_from_provider(db, provider=get_fyers_client(db=db, http_client=mock_client, settings=s))
        assert rec_res["checked"] >= 1

        exp_res = ingest_expired_options_with_quota(
            db,
            provider=get_fyers_client(db=db, http_client=mock_client, settings=s),
            underlying="NIFTY",
            expiry_date=date(2026, 11, 12),
            max_contracts=1,
        )
        assert exp_res["status"] in ("COMPLETED", "QUOTA_EXHAUSTED")

        # Live feature/strategy/ML shadow inference remain disabled by default safety lock
        assert compute_incremental_live_features(db)["status"] == "DISABLED_BY_SAFETY_LOCK"
        assert evaluate_live_strategy_on_completed_candle(db)["status"] == "DISABLED_BY_SAFETY_LOCK"
        assert run_shadow_ml_inference(db)["status"] == "DISABLED_BY_SAFETY_LOCK"

        # With explicit test bypass on minimal isolated DB, verify fail-closed when 99 canonical features / history are incomplete
        strat_res = evaluate_live_strategy_on_completed_candle(
            db, max_staleness_seconds=10**9, bypass_safety_gate_for_test=True
        )
        assert strat_res["dataset_identity"] == ONLINE_STRATEGY_DATASET_IDENTITY
        assert strat_res["status"] in ("READY", "FAILED_CLOSED")
        assert strat_res["execution_authorized"] is False

        ml_res = run_shadow_ml_inference(db, bypass_safety_gate_for_test=True)
        assert ml_res.get("execution_authorized", False) is False
    finally:
        db.close()


def test_broker_live_and_holdout_readiness_endpoints():
    def _override_db():
        s = TestSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    try:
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

        assert client.post("/api/v1/live/ingestion/start", json={}).status_code == 401
        assert client.post("/api/v1/broker/verify-connectivity").status_code == 401
        op_key = get_settings().RISK_OPERATOR_API_KEY
        res = client.post("/api/v1/live/historical-sync", headers={"X-Risk-Auth-Token": op_key})
        assert res.status_code == 200
        assert res.json()["execution_authorized"] is False
    finally:
        app.dependency_overrides.clear()


def test_upstream_analysis_for_completed_candle_and_no_backdating():
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.models.features import MarketFeature
    from app.models.instrument import Instrument
    from app.models.market_candle import MarketCandle
    from app.models.market_structure import StructureStateSnapshot
    from app.models.phase9_intelligence import MarketContextSnapshot, VolatilitySnapshot
    from app.services.live_data.upstream_pipeline import (
        LIVE_UPSTREAM_FEATURE_VERSION,
        LIVE_UPSTREAM_STRUCT_VERSION,
        LIVE_UPSTREAM_VOL_VERSION,
        run_upstream_analysis_for_completed_candle,
    )

    db = TestSessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:NIFTY50-INDEX",
                exchange="NSE",
                underlying="NIFTY",
                symbol="NSE:NIFTY50-INDEX",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.05,
                metadata_source="TEST_FIXTURE",
            )
            db.add(inst)
            db.commit()
            db.refresh(inst)

        vix_inst = db.query(Instrument).filter(Instrument.symbol == "NSE:INDIAVIX").first()
        if vix_inst is None:
            vix_inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:INDIAVIX-INDEX",
                exchange="NSE",
                underlying="INDIAVIX",
                symbol="NSE:INDIAVIX",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.01,
                metadata_source="TEST_FIXTURE",
            )
            db.add(vix_inst)
            db.commit()
            db.refresh(vix_inst)

        base_ts = datetime(2026, 11, 14, 3, 45, tzinfo=timezone.utc)
        for i in range(60):
            ts = base_ts + timedelta(minutes=5 * i)
            osc = (i % 7) * 12.0
            db.execute(
                pg_insert(MarketCandle)
                .values(
                    instrument_id=inst.id,
                    timeframe="5m",
                    timestamp=ts,
                    available_at=ts + timedelta(minutes=5, seconds=1),
                    open=24000.0 + osc,
                    high=24018.0 + osc,
                    low=23990.0 + osc,
                    close=24008.0 + osc,
                    volume=1000 + i,
                    quality_status="VALID",
                    provider="fyers",
                    source_version="1.0.0-live",
                )
                .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
            )
            db.execute(
                pg_insert(MarketCandle)
                .values(
                    instrument_id=vix_inst.id,
                    timeframe="5m",
                    timestamp=ts,
                    available_at=ts + timedelta(minutes=5, seconds=1),
                    open=13.5,
                    high=13.8,
                    low=13.4,
                    close=13.6 + 0.02 * (i % 5),
                    volume=0,
                    quality_status="VALID",
                    provider="fyers",
                    source_version="1.0.0-live",
                )
                .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
            )
        db.commit()

        target_ts = base_ts + timedelta(minutes=5 * 59)
        avail_ts = target_ts + timedelta(minutes=5, seconds=1)
        db.query(MarketFeature).filter(
            MarketFeature.instrument_id == inst.id,
            MarketFeature.timeframe == "5m",
            MarketFeature.timestamp == target_ts,
            MarketFeature.feature_version == LIVE_UPSTREAM_FEATURE_VERSION,
        ).delete()
        db.query(StructureStateSnapshot).filter(
            StructureStateSnapshot.instrument_id == inst.id,
            StructureStateSnapshot.timeframe == "5m",
            StructureStateSnapshot.timestamp == target_ts,
            StructureStateSnapshot.structure_version == LIVE_UPSTREAM_STRUCT_VERSION,
        ).delete()
        db.query(VolatilitySnapshot).filter(
            VolatilitySnapshot.underlying == "NIFTY",
            VolatilitySnapshot.timeframe == "5m",
            VolatilitySnapshot.timestamp == target_ts,
            VolatilitySnapshot.configuration_version == LIVE_UPSTREAM_VOL_VERSION,
        ).delete()
        db.query(MarketContextSnapshot).filter(
            MarketContextSnapshot.underlying == "NIFTY",
            MarketContextSnapshot.timeframe == "5m",
            MarketContextSnapshot.configuration_version == LIVE_UPSTREAM_VOL_VERSION,
        ).delete()
        db.commit()

        res = run_upstream_analysis_for_completed_candle(
            db,
            candle_timestamp=target_ts,
            timeframe="5m",
            candle_available_at=avail_ts,
            symbol="NSE:NIFTY50-INDEX",
        )
        assert res["status"] == "COMPLETED"
        assert res["features_written"] == 1
        assert res["structure_written"] == 1
        assert res["volatility_written"] == 1

        feat = (
            db.query(MarketFeature)
            .filter(
                MarketFeature.instrument_id == inst.id,
                MarketFeature.timeframe == "5m",
                MarketFeature.timestamp == target_ts,
                MarketFeature.feature_version == LIVE_UPSTREAM_FEATURE_VERSION,
            )
            .first()
        )
        assert feat is not None
        assert feat.available_at >= avail_ts

        snap = (
            db.query(StructureStateSnapshot)
            .filter(
                StructureStateSnapshot.instrument_id == inst.id,
                StructureStateSnapshot.timeframe == "5m",
                StructureStateSnapshot.timestamp == target_ts,
                StructureStateSnapshot.structure_version == LIVE_UPSTREAM_STRUCT_VERSION,
            )
            .first()
        )
        assert snap is not None
        assert snap.available_at >= avail_ts

        vsnap = (
            db.query(VolatilitySnapshot)
            .filter(
                VolatilitySnapshot.underlying == "NIFTY",
                VolatilitySnapshot.timeframe == "5m",
                VolatilitySnapshot.timestamp == target_ts,
                VolatilitySnapshot.configuration_version == LIVE_UPSTREAM_VOL_VERSION,
            )
            .first()
        )
        assert vsnap is not None
        assert vsnap.available_at >= avail_ts

        mctx = (
            db.query(MarketContextSnapshot)
            .filter(
                MarketContextSnapshot.underlying == "NIFTY",
                MarketContextSnapshot.timeframe == "5m",
                MarketContextSnapshot.configuration_version == LIVE_UPSTREAM_VOL_VERSION,
            )
            .order_by(MarketContextSnapshot.id.desc())
            .first()
        )
        assert mctx is not None
        assert mctx.as_of >= avail_ts
    finally:
        db.close()


def test_worker_refuses_restart_while_previous_thread_alive(monkeypatch):
    from app.services.live_data import ingestion as ing_mod

    db = TestSessionLocal()
    try:
        s = Settings(
            FYERS_DATA_ENABLED=True,
            FYERS_CLIENT_ID="TESTCLIENT-100",
            FYERS_SECRET_KEY="test-secret",
            FYERS_REDIRECT_URI="http://127.0.0.1:8001/api/v1/broker/auth/callback",
            FYERS_TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
        )
        monkeypatch.setattr(ing_mod, "get_auth_status", lambda db_, settings_=None: {"authenticated": True})
        monkeypatch.setattr(ing_mod._WORKER_MANAGER, "is_running", lambda: True)
        res = ing_mod.start_live_ingestion_job(db, settings=s, spawn_worker=True)
        assert res["started"] is False
        assert res["status"] in ("ALREADY_RUNNING", "PREVIOUS_WORKER_THREAD_STILL_ALIVE")
    finally:
        db.close()


def test_future_data_exclusion_and_parity_missing_predictions():
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.models.instrument import Instrument
    from app.models.market_candle import MarketCandle
    from app.services.live_data.feature_updates import compute_incremental_live_features
    from app.services.live_data.parity import run_historical_vs_live_parity_audit

    db = TestSessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            inst = Instrument(
                symbol="NSE:NIFTY50-INDEX",
                name="NIFTY 50",
                exchange="NSE",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.05,
                is_active=True,
            )
            db.add(inst)
            db.commit()
            db.refresh(inst)

        future_ts = datetime(2026, 11, 11, 4, 0, tzinfo=timezone.utc)
        db.execute(
            pg_insert(MarketCandle)
            .values(
                instrument_id=inst.id,
                timeframe="5m",
                timestamp=future_ts,
                available_at=future_ts + timedelta(minutes=10),
                open=24100.0,
                high=24110.0,
                low=24090.0,
                close=24105.0,
                volume=500,
                quality_status="VALID",
                provider="fyers",
                source_version="1.0.0-live",
            )
            .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
        )
        db.commit()

        fut_res = compute_incremental_live_features(
            db,
            candle_timestamp=future_ts,
            as_of_timestamp=future_ts + timedelta(minutes=5),
            bypass_safety_gate_for_test=True,
        )
        assert fut_res["status"] == "FAILED_CLOSED"
        assert fut_res["reason"] == "CANDLE_FUTURE_AVAILABLE"

        parity_res = run_historical_vs_live_parity_audit(db, sample_count=100)
        assert parity_res["parity_passed"] is False
    finally:
        db.close()


def test_persist_completed_candle_returning_and_indiavix_alias():
    from app.models.market_candle import MarketCandle
    from app.services.live_data.candle_aggregator import persist_completed_candle

    db = TestSessionLocal()
    try:
        vix_inst = db.query(Instrument).filter(Instrument.symbol == "NSE:INDIAVIX").first()
        if vix_inst is None:
            vix_inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:INDIAVIX-INDEX",
                exchange="NSE",
                underlying="INDIAVIX",
                symbol="NSE:INDIAVIX",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.01,
                metadata_source="TEST_FIXTURE",
            )
            db.add(vix_inst)
            db.commit()
            db.refresh(vix_inst)

        ts = datetime(2026, 11, 16, 4, 0, tzinfo=timezone.utc)
        db.query(MarketCandle).filter(
            MarketCandle.instrument_id == vix_inst.id,
            MarketCandle.timeframe == "5m",
            MarketCandle.timestamp == ts,
        ).delete()
        db.commit()

        bar = {
            "symbol": "NSE:INDIAVIX-INDEX",
            "timeframe": "5m",
            "timestamp": ts,
            "available_at": ts + timedelta(minutes=5, seconds=1),
            "open": 13.5,
            "high": 13.8,
            "low": 13.4,
            "close": 13.6,
            "volume": 0,
            "completed": True,
            "quality_status": "VALID",
        }
        assert persist_completed_candle(db, bar) is True
        assert persist_completed_candle(db, bar) is False

        stored = (
            db.query(MarketCandle)
            .filter(
                MarketCandle.instrument_id == vix_inst.id,
                MarketCandle.timeframe == "5m",
                MarketCandle.timestamp == ts,
            )
            .first()
        )
        assert stored is not None
    finally:
        db.close()


def _write_ci_frozen_policy_fixture(tmp_path):
    import hashlib
    import joblib
    import numpy as np
    import pandas as pd
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler
    from app.services.live_data.shadow_inference import (
        EXPECTED_POLICY_VERSION,
        EXPECTED_PRIMARY_CANDIDATE_UID,
        EXPECTED_THRESHOLD,
    )
    from app.services.ml.configuration import load_ml_config
    from app.services.ml.feature_registry import build_feature_registry

    cfg = load_ml_config()
    reg = build_feature_registry(
        include_derivatives=False,
        include_directional=False,
        schema_version=cfg.feature_schema_version,
    )
    cols = [f.feature_name for f in reg]
    assert len(cols) == 99

    rng = np.random.default_rng(42)
    X = pd.DataFrame(rng.normal(size=(120, 99)), columns=cols)
    y = (X[cols[0]] + rng.normal(scale=0.5, size=120) > 0).astype(int)

    raw_pipe = Pipeline([("scaler", StandardScaler()), ("lr", LogisticRegression(max_iter=200))])
    raw_pipe.fit(X, y)
    cal_pipe = CalibratedClassifierCV(raw_pipe, method="sigmoid", cv=3)
    cal_pipe.fit(X, y)

    raw_path = tmp_path / "binary_movement_pipeline.joblib"
    cal_path = tmp_path / "binary_movement_calibrator_sigmoid.joblib"
    schema_path = tmp_path / "feature_schema.json"
    joblib.dump(raw_pipe, raw_path)
    joblib.dump(cal_pipe, cal_path)
    schema_path.write_text(json.dumps({"feature_list": cols}), encoding="utf-8")

    def _sha256(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    policy = {
        "policy_version": EXPECTED_POLICY_VERSION,
        "status": "RESEARCH_ONLY",
        "production_approved": False,
        "execution_authorized": False,
        "live_trading_enabled": False,
        "fyers_deferred": True,
        "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
        "primary_candidate": {
            "model_uid": EXPECTED_PRIMARY_CANDIDATE_UID,
            "n_features": 99,
            "raw_artifact_path": str(raw_path),
            "raw_artifact_checksum": _sha256(raw_path),
            "calibrated_artifact_path": str(cal_path),
            "calibrated_artifact_checksum": _sha256(cal_path),
            "feature_schema_path": str(schema_path),
            "feature_schema_checksum": _sha256(schema_path),
        },
        "operating_point": {
            "target_coverage": 0.30,
            "score_type": "RAW_MOVEMENT_SCORE",
            "threshold_value": EXPECTED_THRESHOLD,
            "calibrated_threshold_reused": False,
            "threshold_provenance": {
                "fitted_before_scoring_period": True,
                "holdout_inspected": False,
            },
        },
    }
    pol_path = tmp_path / "frozen_research_policy_11d5.json"
    pol_path.write_text(json.dumps(policy), encoding="utf-8")
    return pol_path


def test_e2e_live_pipeline_warmup_late_availability_prefix_invariance_and_missing_inputs(tmp_path, monkeypatch):
    import math
    from zoneinfo import ZoneInfo
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.market_data.services.trading_calendar import is_nse_trading_day
    from app.models.chart_patterns import DetectedChartPattern
    from app.models.features import MarketFeature
    from app.models.market_candle import MarketCandle
    from app.models.market_structure import StructureStateSnapshot
    from app.models.ml import MLResearchDecisionLog
    from app.models.patterns import DetectedPattern
    from app.models.phase9_intelligence import MarketContextSnapshot, VolatilitySnapshot
    from app.models.setups import DetectedSetup
    from app.services.live_data.feature_updates import (
        ONLINE_FEATURE_SOURCE_IDENTITY,
        compute_incremental_live_features,
    )
    from app.services.live_data.shadow_inference import (
        EXPECTED_POLICY_VERSION,
        EXPECTED_PRIMARY_CANDIDATE_UID,
        EXPECTED_THRESHOLD,
        run_shadow_ml_inference,
    )
    from app.services.live_data.strategy_updates import ONLINE_STRATEGY_DATASET_IDENTITY
    from app.services.live_data.upstream_pipeline import (
        LIVE_UPSTREAM_FEATURE_VERSION,
        initialize_live_upstream_warmup,
        run_upstream_analysis_for_completed_candle,
    )
    from app.services.ml import frozen_policy as frozen_policy_mod

    art_ok, _ = frozen_policy_mod.verify_frozen_policy_artifacts(frozen_policy_mod.load_frozen_research_policy())
    if not art_ok:
        pol_path = _write_ci_frozen_policy_fixture(tmp_path)
        monkeypatch.setattr(frozen_policy_mod, "DEFAULT_FROZEN_POLICY_PATH", pol_path)

    IST = ZoneInfo("Asia/Kolkata")
    db = TestSessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:NIFTY50-INDEX",
                exchange="NSE",
                underlying="NIFTY",
                symbol="NSE:NIFTY50-INDEX",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.05,
                metadata_source="TEST_FIXTURE",
            )
            db.add(inst)
            db.commit()
            db.refresh(inst)

        vix_inst = db.query(Instrument).filter(Instrument.symbol == "NSE:INDIAVIX").first()
        if vix_inst is None:
            vix_inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:INDIAVIX-INDEX",
                exchange="NSE",
                underlying="INDIAVIX",
                symbol="NSE:INDIAVIX",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.01,
                metadata_source="TEST_FIXTURE",
            )
            db.add(vix_inst)
            db.commit()
            db.refresh(vix_inst)

        # Clean isolated test DB records so historical-version substitution is impossible
        for model, filt in [
            (MarketFeature, MarketFeature.instrument_id == inst.id),
            (StructureStateSnapshot, StructureStateSnapshot.instrument_id == inst.id),
            (DetectedPattern, DetectedPattern.instrument_id == inst.id),
            (DetectedChartPattern, DetectedChartPattern.instrument_id == inst.id),
            (DetectedSetup, DetectedSetup.instrument_id == inst.id),
            (VolatilitySnapshot, VolatilitySnapshot.underlying == "NIFTY"),
            (MarketContextSnapshot, MarketContextSnapshot.underlying == "NIFTY"),
            (StrategyDecisionLedger, StrategyDecisionLedger.research_profile == ONLINE_STRATEGY_DATASET_IDENTITY),
            (MLResearchDecisionLog, MLResearchDecisionLog.mode == "LIVE_SHADOW"),
            (MarketCandle, MarketCandle.instrument_id.in_((inst.id, vix_inst.id))),
        ]:
            db.query(model).filter(filt).delete(synchronize_session=False)
        db.commit()

        # Pick 60 consecutive NSE trading days ending at >= 2026-11-18
        trading_days = []
        d = date(2026, 11, 20)
        while len(trading_days) < 60:
            if is_nse_trading_day(d):
                trading_days.append(d)
            d -= timedelta(days=1)
        trading_days.reverse()
        prev_day = trading_days[-2]
        curr_day = trading_days[-1]

        def _add_bar(inst_id: int, tf: str, ts: datetime, close_dt: datetime, base_p: float, i: int, is_vix: bool = False):
            osc = (0.04 * (i % 5)) if is_vix else ((i % 7) * 14.0 + i * 0.5)
            spread = 0.25 if is_vix else 20.0
            o = round(base_p + osc, 2)
            c = round(o + (0.05 if is_vix else (6.0 if i % 2 == 0 else -4.0)), 2)
            h = round(max(o, c) + spread, 2)
            l = round(min(o, c) - spread, 2)
            db.execute(
                pg_insert(MarketCandle)
                .values(
                    instrument_id=inst_id,
                    timeframe=tf,
                    timestamp=ts,
                    available_at=close_dt + timedelta(seconds=2),
                    open=o,
                    high=h,
                    low=l,
                    close=c,
                    volume=0 if is_vix else (10000 + i * 50),
                    quality_status="VALID",
                    provider="fyers",
                    source_version="FYERS_LIVE_V3",
                )
                .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
            )

        # 1D: 59 prior sessions (latest completed session = prev_day, 15:30 IST / 10:00 UTC)
        for i, td in enumerate(trading_days[:-1]):
            ts_1d = datetime(td.year, td.month, td.day, 15, 30, tzinfo=IST).astimezone(timezone.utc)
            _add_bar(inst.id, "1d", ts_1d, ts_1d, 24000.0, i)
            _add_bar(vix_inst.id, "1d", ts_1d, ts_1d, 13.5, i, is_vix=True)

        # 1H: last 10 sessions (7 bars/day up to prev_day) + 1 completed bar on curr_day (09:15-10:15 IST)
        h_idx = 0
        for td in trading_days[-10:-1]:
            for hr, mn, dur in [(9, 15, 60), (10, 15, 60), (11, 15, 60), (12, 15, 60), (13, 15, 60), (14, 15, 60), (15, 15, 15)]:
                ts_1h = datetime(td.year, td.month, td.day, hr, mn, tzinfo=IST).astimezone(timezone.utc)
                _add_bar(inst.id, "1h", ts_1h, ts_1h + timedelta(minutes=dur), 24100.0, h_idx)
                _add_bar(vix_inst.id, "1h", ts_1h, ts_1h + timedelta(minutes=dur), 13.5, h_idx, is_vix=True)
                h_idx += 1
        ts_1h_curr = datetime(curr_day.year, curr_day.month, curr_day.day, 9, 15, tzinfo=IST).astimezone(timezone.utc)
        _add_bar(inst.id, "1h", ts_1h_curr, ts_1h_curr + timedelta(minutes=60), 24100.0, h_idx)
        _add_bar(vix_inst.id, "1h", ts_1h_curr, ts_1h_curr + timedelta(minutes=60), 13.5, h_idx, is_vix=True)

        # 15M: 40 bars across prev_day + 5 bars on curr_day (09:15..10:15 IST, last closes at 10:30 IST)
        m15_idx = 0
        for td in trading_days[-3:-1]:
            for k in range(25):
                ts_15 = datetime(td.year, td.month, td.day, 9, 15, tzinfo=IST).astimezone(timezone.utc) + timedelta(minutes=15 * k)
                _add_bar(inst.id, "15m", ts_15, ts_15 + timedelta(minutes=15), 24150.0, m15_idx)
                _add_bar(vix_inst.id, "15m", ts_15, ts_15 + timedelta(minutes=15), 13.5, m15_idx, is_vix=True)
                m15_idx += 1
        for k in range(5):
            ts_15 = datetime(curr_day.year, curr_day.month, curr_day.day, 9, 15, tzinfo=IST).astimezone(timezone.utc) + timedelta(minutes=15 * k)
            _add_bar(inst.id, "15m", ts_15, ts_15 + timedelta(minutes=15), 24150.0, m15_idx)
            _add_bar(vix_inst.id, "15m", ts_15, ts_15 + timedelta(minutes=15), 13.5, m15_idx, is_vix=True)
            m15_idx += 1

        # 5M: 7 prior trading days (spans previous calendar week for PWH/PWL + >= 200 bars for SMA-200) + curr_day (16 bars: 09:15..10:30 IST -> target_ts = 10:30 IST, close = 10:35 IST)
        m5_idx = 0
        for td in trading_days[-8:-1]:
            for k in range(75):
                ts_5 = datetime(td.year, td.month, td.day, 9, 15, tzinfo=IST).astimezone(timezone.utc) + timedelta(minutes=5 * k)
                _add_bar(inst.id, "5m", ts_5, ts_5 + timedelta(minutes=5), 24200.0, m5_idx)
                _add_bar(vix_inst.id, "5m", ts_5, ts_5 + timedelta(minutes=5), 13.5, m5_idx, is_vix=True)
                m5_idx += 1
        for k in range(16):
            ts_5 = datetime(curr_day.year, curr_day.month, curr_day.day, 9, 15, tzinfo=IST).astimezone(timezone.utc) + timedelta(minutes=5 * k)
            _add_bar(inst.id, "5m", ts_5, ts_5 + timedelta(minutes=5), 24200.0, m5_idx)
            _add_bar(vix_inst.id, "5m", ts_5, ts_5 + timedelta(minutes=5), 13.5, m5_idx, is_vix=True)
            m5_idx += 1
        db.commit()

        target_ts = datetime(curr_day.year, curr_day.month, curr_day.day, 9, 15, tzinfo=IST).astimezone(timezone.utc) + timedelta(minutes=5 * 15)
        target_close = target_ts + timedelta(minutes=5)
        late_avail = target_close + timedelta(seconds=2)

        # Warm up 1d, 1h, 15m, 5m strictly using genuine live upstream versions
        warm_res = initialize_live_upstream_warmup(
            db,
            as_of_timestamp=late_avail,
            computed_at=late_avail,
            trailing_bars_per_tf={"1d": 2, "1h": 4, "15m": 4, "5m": 8},
        )
        assert warm_res["status"] == "COMPLETED"
        assert warm_res["by_timeframe"]["1d"]["features_written"] >= 1
        assert warm_res["by_timeframe"]["1h"]["features_written"] >= 1

        # Trigger latest completed 5m candle upstream analysis (late availability = close + 2s)
        up_res = run_upstream_analysis_for_completed_candle(
            db,
            candle_timestamp=target_ts,
            timeframe="5m",
            candle_available_at=late_avail,
            symbol="NSE:NIFTY50-INDEX",
            computed_at=late_avail,
        )
        assert up_res["status"] == "COMPLETED"
        assert up_res["features_written"] == 1
        assert up_res["volatility_written"] == 1

        # 1) Too-early inference (before late_avail = close + 2s) MUST fail closed
        early_res = run_shadow_ml_inference(
            db,
            candle_timestamp=target_ts,
            as_of_timestamp=target_close + timedelta(seconds=1),
            live_upstream_mode=True,
            persist_audit=False,
            bypass_safety_gate_for_test=True,
        )
        assert early_res["status"] == "FAILED_CLOSED"
        assert early_res["decision"] == "REJECTED"
        assert "CANDLE_FUTURE_AVAILABLE" in early_res["rejection_reasons"]

        # 2) Inference after late_avail (close + 5s) MUST succeed end-to-end with genuine live versions
        eval_ok = target_close + timedelta(seconds=5)
        feat_before = compute_incremental_live_features(
            db,
            candle_timestamp=target_ts,
            as_of_timestamp=eval_ok,
            live_upstream_mode=True,
            bypass_safety_gate_for_test=True,
        )
        assert feat_before["status"] == "READY", f"feat_before failed: {feat_before}"
        assert feat_before["feature_count"] == 99
        assert datetime.fromisoformat(feat_before["available_at"]) >= late_avail

        ml_res = run_shadow_ml_inference(
            db,
            candle_timestamp=target_ts,
            as_of_timestamp=eval_ok,
            live_upstream_mode=True,
            persist_audit=True,
            bypass_safety_gate_for_test=True,
        )
        assert ml_res["execution_authorized"] is False
        assert ml_res.get("audit_logged") is True
        assert ml_res["raw_movement_score"] is not None, f"ml_res had None raw_movement_score: {ml_res}"
        assert math.isfinite(float(ml_res["raw_movement_score"]))
        assert math.isfinite(float(ml_res["calibrated_movement_probability"]))
        assert ml_res["model_uid"] == EXPECTED_PRIMARY_CANDIDATE_UID
        assert ml_res["policy_version"] == EXPECTED_POLICY_VERSION
        assert float(ml_res["threshold_value"]) == pytest.approx(EXPECTED_THRESHOLD)

        canon_row = (
            db.query(MarketFeature)
            .filter(
                MarketFeature.instrument_id == inst.id,
                MarketFeature.timeframe == "5m",
                MarketFeature.timestamp == target_ts,
                MarketFeature.feature_version == "CANONICAL_99_LIVE_V1",
            )
            .first()
        )
        assert canon_row is not None
        assert len(canon_row.features_json) == 99
        assert canon_row.available_at >= late_avail

        ledger_row = (
            db.query(StrategyDecisionLedger)
            .filter(
                StrategyDecisionLedger.research_profile == ONLINE_STRATEGY_DATASET_IDENTITY,
                StrategyDecisionLedger.decision_timestamp == target_ts,
            )
            .first()
        )
        assert ledger_row is not None
        assert ledger_row.available_at >= late_avail
        assert ledger_row.execution_authorized is False

        audit_row = (
            db.query(MLResearchDecisionLog)
            .filter(
                MLResearchDecisionLog.mode == "LIVE_SHADOW",
                MLResearchDecisionLog.decision_timestamp == target_ts,
            )
            .first()
        )
        assert audit_row is not None
        assert audit_row.model_uid == EXPECTED_PRIMARY_CANDIDATE_UID
        assert audit_row.execution_authorized is False
        assert audit_row.raw_movement_score is not None and math.isfinite(float(audit_row.raw_movement_score))
        assert audit_row.calibrated_movement_probability is not None and math.isfinite(
            float(audit_row.calibrated_movement_probability)
        )

        # 3) Future-data exclusion / prefix invariance: add subsequent 5m bar (+2000 pts) and verify target_ts is unchanged
        fut_ts = target_ts + timedelta(minutes=5)
        fut_close = fut_ts + timedelta(minutes=5)
        fut_avail = fut_close + timedelta(seconds=2)
        db.execute(
            pg_insert(MarketCandle)
            .values(
                instrument_id=inst.id,
                timeframe="5m",
                timestamp=fut_ts,
                available_at=fut_avail,
                open=26200.0,
                high=26300.0,
                low=26150.0,
                close=26250.0,
                volume=99999,
                quality_status="VALID",
                provider="fyers",
                source_version="FYERS_LIVE_V3",
            )
            .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
        )
        db.commit()
        run_upstream_analysis_for_completed_candle(
            db,
            candle_timestamp=fut_ts,
            timeframe="5m",
            candle_available_at=fut_avail,
            symbol="NSE:NIFTY50-INDEX",
            computed_at=fut_avail,
        )
        feat_after = compute_incremental_live_features(
            db,
            candle_timestamp=target_ts,
            as_of_timestamp=target_close + timedelta(minutes=10),
            live_upstream_mode=True,
            bypass_safety_gate_for_test=True,
        )
        assert feat_after["status"] == "READY"
        for k, v0 in feat_before["feature_vector"].items():
            v1 = feat_after["feature_vector"][k]
            if v0 is None or v1 is None:
                assert v0 == v1
            else:
                assert abs(v0 - v1) <= 1e-12, f"Future leak in feature {k}: {v0} vs {v1}"

        ml_after = run_shadow_ml_inference(
            db,
            candle_timestamp=target_ts,
            as_of_timestamp=target_close + timedelta(minutes=10),
            live_upstream_mode=True,
            persist_audit=False,
            bypass_safety_gate_for_test=True,
        )
        assert abs(float(ml_after["raw_movement_score"]) - float(ml_res["raw_movement_score"])) <= 1e-12
        assert abs(float(ml_after["calibrated_movement_probability"]) - float(ml_res["calibrated_movement_probability"])) <= 1e-12

        # 4) Missing live 1d input MUST fail closed (no historical-version fallback)
        db.query(MarketFeature).filter(
            MarketFeature.instrument_id == inst.id,
            MarketFeature.timeframe == "1d",
            MarketFeature.feature_version == LIVE_UPSTREAM_FEATURE_VERSION,
        ).delete(synchronize_session=False)
        db.commit()
        miss_res = run_shadow_ml_inference(
            db,
            candle_timestamp=target_ts,
            as_of_timestamp=eval_ok,
            live_upstream_mode=True,
            persist_audit=False,
            bypass_safety_gate_for_test=True,
        )
        assert miss_res["status"] == "FAILED_CLOSED"
        assert miss_res["decision"] == "REJECTED"
        assert "MISSING_MANDATORY_FEATURE_HISTORY" in miss_res["rejection_reasons"]
    finally:
        db.close()


def test_holdout_readiness_matches_live_canonical_feature_timestamps():
    from zoneinfo import ZoneInfo
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.models.features import MarketFeature
    from app.models.live_data import DataGapRecord
    from app.models.market_candle import MarketCandle
    from app.services.ml.frozen_policy import check_independent_holdout_readiness, load_frozen_research_policy

    IST = ZoneInfo("Asia/Kolkata")
    db = TestSessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:NIFTY50-INDEX",
                exchange="NSE",
                underlying="NIFTY",
                symbol="NSE:NIFTY50-INDEX",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.05,
                metadata_source="TEST_FIXTURE",
            )
            db.add(inst)
            db.commit()
            db.refresh(inst)

        # Clean post-2026-11-09 rows in isolated test DB
        cutoff_utc = datetime(2026, 11, 9, 18, 30, tzinfo=timezone.utc)
        db.query(DataGapRecord).filter(DataGapRecord.instrument_symbol == "NSE:NIFTY50-INDEX").delete(synchronize_session=False)
        db.query(MarketFeature).filter(MarketFeature.instrument_id == inst.id, MarketFeature.timestamp > cutoff_utc).delete(synchronize_session=False)
        db.query(MarketCandle).filter(MarketCandle.instrument_id == inst.id, MarketCandle.timestamp > cutoff_utc).delete(synchronize_session=False)
        db.commit()

        sess_date = date(2026, 11, 25)
        start_utc = datetime(sess_date.year, sess_date.month, sess_date.day, 9, 15, tzinfo=IST).astimezone(timezone.utc)
        for k in range(75):
            ts = start_utc + timedelta(minutes=5 * k)
            db.execute(
                pg_insert(MarketCandle)
                .values(
                    instrument_id=inst.id,
                    timeframe="5m",
                    timestamp=ts,
                    available_at=ts + timedelta(minutes=5, seconds=1),
                    open=24500.0 + k,
                    high=24510.0 + k,
                    low=24495.0 + k,
                    close=24505.0 + k,
                    volume=5000,
                    quality_status="VALID",
                    provider="fyers",
                    source_version="FYERS_LIVE_V3",
                )
                .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
            )
        db.commit()

        policy = load_frozen_research_policy()
        # 1) No CANONICAL_99_LIVE_V1 rows -> 0 eligible sessions
        r0 = check_independent_holdout_readiness(db, policy)
        assert r0["eligible_sessions_available"] == 0
        assert r0["matched_canonical_live_feature_version"] == "CANONICAL_99_LIVE_V1"
        assert r0["labels_inspected"] is False

        # 2) Mismatched timestamps (shifted +1 min) -> still 0 eligible sessions
        for k in range(75):
            ts = start_utc + timedelta(minutes=5 * k + 1)
            db.execute(
                pg_insert(MarketFeature)
                .values(
                    instrument_id=inst.id,
                    timeframe="5m",
                    timestamp=ts,
                    candle_close_time=ts + timedelta(minutes=5),
                    available_at=ts + timedelta(minutes=5, seconds=2),
                    feature_version="CANONICAL_99_LIVE_V1",
                    source_dataset_version="ONLINE_LIVE_FEATURES_V1",
                    quality_status="VALID",
                    features_json={},
                    unavailable_features=[],
                )
                .on_conflict_do_nothing(constraint="uq_market_features_inst_tf_ts_ver")
            )
        db.commit()
        r1 = check_independent_holdout_readiness(db, policy)
        assert r1["eligible_sessions_available"] == 0

        # 3) Exact matching timestamps with available_at >= candle_close_time -> 1 eligible session
        db.query(MarketFeature).filter(MarketFeature.instrument_id == inst.id, MarketFeature.timestamp > cutoff_utc).delete(synchronize_session=False)
        for k in range(75):
            ts = start_utc + timedelta(minutes=5 * k)
            db.execute(
                pg_insert(MarketFeature)
                .values(
                    instrument_id=inst.id,
                    timeframe="5m",
                    timestamp=ts,
                    candle_close_time=ts + timedelta(minutes=5),
                    available_at=ts + timedelta(minutes=5, seconds=2),
                    feature_version="CANONICAL_99_LIVE_V1",
                    source_dataset_version="ONLINE_LIVE_FEATURES_V1",
                    quality_status="VALID",
                    features_json={},
                    unavailable_features=[],
                )
                .on_conflict_do_nothing(constraint="uq_market_features_inst_tf_ts_ver")
            )
        db.commit()
        r2 = check_independent_holdout_readiness(db, policy)
        assert r2["eligible_sessions_available"] == 1
        assert r2["holdout_status"] == "INDEPENDENT_HOLDOUT_PENDING"
        assert r2["labels_inspected"] is False
    finally:
        db.close()
