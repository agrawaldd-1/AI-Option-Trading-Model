import json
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
    Use dedicated `nifty_options_test` database when available so mocked tests
    never write to operational or independent-holdout tables.
    """
    base_url = get_settings().DATABASE_URL
    if base_url.endswith("/nifty_options_ai"):
        test_url = base_url.rsplit("/", 1)[0] + "/nifty_options_test"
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
        except Exception:
            pass
    return SessionLocal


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

        # With explicit test bypass, verify causal feature -> strategy ledger -> shadow ML integration
        strat_res = evaluate_live_strategy_on_completed_candle(
            db, max_staleness_seconds=10**9, bypass_safety_gate_for_test=True
        )
        assert strat_res["dataset_identity"] == ONLINE_STRATEGY_DATASET_IDENTITY
        assert strat_res["status"] == "READY"
        assert strat_res["execution_authorized"] is False

        ledger_row = (
            db.query(StrategyDecisionLedger)
            .filter(StrategyDecisionLedger.research_profile == ONLINE_STRATEGY_DATASET_IDENTITY)
            .first()
        )
        assert ledger_row is not None

        ml_res = run_shadow_ml_inference(db, require_live_ledger=True, bypass_safety_gate_for_test=True)
        assert ml_res.get("execution_authorized", False) is False
        assert "live_strategy_ledger" in ml_res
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
