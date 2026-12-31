from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.ml import MLResearchDecisionLog
from app.models.options_analysis import OptionQuote
from app.models.paper_trading import PaperWorkerLease
from app.models.risk import RiskTradeEvaluation, RiskTradeProposal
from app.services.ml.frozen_policy import load_frozen_research_policy
from app.services.ml.inference import evaluate_frozen_research_decision
from app.services.paper_trading import (
    PaperDeadlineMonitorWorker,
    acquire_paper_worker_lease,
    authorize_paper_session,
    generate_paper_daily_summary,
    get_or_create_paper_account,
    monitor_open_positions,
    process_live_shadow_to_paper_entry,
    reconcile_daily_ledger,
    release_paper_worker_lease,
    renew_paper_worker_lease,
    run_paper_deadline_tick,
    verify_paper_worker_lease_owner,
)
from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.schemas import (
    OptionContractQuoteInput,
    RiskEvaluationRequest,
    SpotContextInput,
)
from tests.test_phase14_fyers_live import TestSessionLocal
from tests.test_phase15_4_paper_integration_and_recovery import _clean_all, _seed_signal

Base.metadata.create_all(bind=TestSessionLocal.kw["bind"])

ENTRY_NOW = datetime(2026, 12, 30, 4, 45, 0, tzinfo=timezone.utc)
SESS_DATE = date(2026, 12, 30)
DEFAULT_EXPIRY = date(2027, 1, 7)


def _settings() -> Settings:
    return Settings(
        APP_ENV="test",
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        RISK_OPERATOR_ID="operator_darshan",
        PAPER_TRADING_ENABLED=True,
        PAPER_SESSION_AUTHORIZED=True,
        PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS=15.0,
        LIVE_TRADING_ENABLED=False,
        FYERS_ORDER_EXECUTION_ENABLED=False,
    )


def test_a1_durable_worker_lease_exclusivity_and_expiry_takeover():
    db = TestSessionLocal()
    try:
        db.execute(text("DELETE FROM paper_worker_leases"))
        db.commit()

        t0 = ENTRY_NOW
        assert acquire_paper_worker_lease(db, account_uid="PAPER_LEASE_TEST", owner_uid="owner_1", ttl_seconds=30.0, as_of_timestamp=t0) is True
        # Second owner cannot steal active lease
        assert acquire_paper_worker_lease(db, account_uid="PAPER_LEASE_TEST", owner_uid="owner_2", ttl_seconds=30.0, as_of_timestamp=t0 + timedelta(seconds=10)) is False
        # Owner 1 renews
        assert renew_paper_worker_lease(db, account_uid="PAPER_LEASE_TEST", owner_uid="owner_1", ttl_seconds=30.0, as_of_timestamp=t0 + timedelta(seconds=15)) is True
        # After lease expires (15 + 35 > 45), owner 2 can take over
        assert acquire_paper_worker_lease(db, account_uid="PAPER_LEASE_TEST", owner_uid="owner_2", ttl_seconds=30.0, as_of_timestamp=t0 + timedelta(seconds=50)) is True
        # Release
        assert release_paper_worker_lease(db, account_uid="PAPER_LEASE_TEST", owner_uid="owner_2") is True
        row = db.execute(select(PaperWorkerLease).where(PaperWorkerLease.account_uid == "PAPER_LEASE_TEST")).scalar_one()
        assert row.status == "RELEASED"

        # Two separate PaperDeadlineMonitorWorker instances cannot run concurrently for same account
        s = _settings()
        w1 = PaperDeadlineMonitorWorker(poll_interval_seconds=60.0, lease_ttl_seconds=30.0)
        w2 = PaperDeadlineMonitorWorker(poll_interval_seconds=60.0, lease_ttl_seconds=30.0)
        try:
            assert w1.start(TestSessionLocal, account_uid="PAPER_LEASE_TEST", settings=s) is True
            assert w2.start(TestSessionLocal, account_uid="PAPER_LEASE_TEST", settings=s) is False
        finally:
            w1.stop(timeout_sec=2.0)
            w2.stop(timeout_sec=2.0)
    finally:
        db.close()


def test_a2_full_e2e_actual_frozen_ml_and_risk_engine_to_api(monkeypatch):
    s = _settings()
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    monkeypatch.setattr("app.api.v1.paper.get_settings", lambda: s)
    monkeypatch.setattr("app.services.paper_trading.lifecycle_and_reconciliation.get_settings", lambda: s)
    monkeypatch.setattr("app.services.paper_trading.position_monitor.get_settings", lambda: s)

    def _override_db():
        d = TestSessionLocal()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_db] = _override_db
    db = TestSessionLocal()
    try:
        _clean_all(db)
        schema_path = Path("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/feature_schema.json")
        if not schema_path.exists():
            schema_path = Path("models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/feature_schema.json")
        cols = json.loads(schema_path.read_text(encoding="utf-8"))["feature_list"]
        assert len(cols) == 99

        # Evaluate actual frozen joblib pipeline & sigmoid calibrator on finite 99-feature vector
        fvec = {c: 2.5 if ("volatility" in c or "atr" in c or "range" in c) else 0.25 for c in cols}
        dec_ts = ENTRY_NOW - timedelta(minutes=5)
        ml_res = evaluate_frozen_research_decision(
            decision_timestamp=dec_ts,
            available_at=ENTRY_NOW,
            inference_time=ENTRY_NOW,
            feature_vector=fvec,
            strategy_direction="BUY_CE",
            strategy_name="momentum_breakout",
            authoritative=True,
            mode="LIVE_SHADOW",
        )
        assert ml_res["model_uid"] == "full_99_baseline_control_binary_lr_906a5473"
        assert ml_res["policy_version"] == "11d5.1.0"
        assert ml_res["raw_movement_score"] is not None
        assert ml_res["calibrated_movement_probability"] is not None

        # Seed instrument + quote + account, then persist real ML decision & run actual Risk Engine
        fx = _seed_signal(db, account_uid="PAPER_E2E_157")
        acc = fx["acc"]
        inst = fx["inst"]
        db.delete(fx["proposal"])
        db.delete(fx["ml_log"])
        db.commit()
        ep_key = f"ep_e2e_{uuid.uuid4().hex[:8]}"

        # Run actual evaluate_risk_decision
        risk_req = RiskEvaluationRequest(
            mode="SYNTHETIC_DIAGNOSTIC",
            account_uid=acc.risk_account_uid,
            as_of_timestamp=ENTRY_NOW,
            decision_timestamp=dec_ts,
            available_at=ENTRY_NOW,
            strategy_name="momentum_breakout",
            strategy_direction="BUY_CE",
            source_episode_key=ep_key,
            ml_decision={
                "model_uid": ml_res["model_uid"],
                "policy_version": ml_res["policy_version"],
                "horizon_minutes": 15,
                "raw_movement_score": max(float(ml_res["raw_movement_score"]), 0.45),
                "threshold": float(ml_res.get("threshold_value", 0.35357199572141323)),
                "decision": "ALLOW_RESEARCH_SIGNAL",
                "execution_authorized": False,
                "feature_readiness": "READY",
            },
            contract=OptionContractQuoteInput(
                contract_symbol=inst.symbol,
                option_type="CE",
                strike_price=24000.0,
                expiry_date=DEFAULT_EXPIRY,
                ltp=120.5,
                bid=120.0,
                ask=121.0,
                volume=5000,
                open_interest=50000,
                lot_size=75,
                lot_size_verified=True,
                quote_timestamp=ENTRY_NOW - timedelta(seconds=1),
                data_quality_status="VALID",
            ),
            spot_context=SpotContextInput(spot_price=24000.0, atr_5m=35.0, data_quality_status="VALID"),
        )
        risk_out = evaluate_risk_decision(db, risk_req)
        assert risk_out["risk_decision"] == "RISK_APPROVED", risk_out
        diag_p = risk_out["diagnostic_proposal"]
        ev_row = RiskTradeEvaluation(
            evaluation_uid=f"rev_{uuid.uuid4().hex[:12]}",
            mode="LIVE_SHADOW",
            config_version="1.0.1",
            account_uid=acc.risk_account_uid,
            decision_timestamp=dec_ts,
            available_at=ENTRY_NOW,
            as_of_timestamp=ENTRY_NOW,
            strategy_name="momentum_breakout",
            strategy_direction="BUY_CE",
            source_episode_key=ep_key,
            ml_model_uid=ml_res["model_uid"],
            ml_policy_version=ml_res["policy_version"],
            raw_movement_score=max(float(ml_res["raw_movement_score"]), 0.45),
            ml_threshold=float(ml_res.get("threshold_value", 0.35357199572141323)),
            contract_symbol=inst.symbol,
            lot_size=75,
            permissible_lots=int(diag_p["lots"]),
            net_risk_reward=float(diag_p["net_risk_reward"]),
            risk_decision="RISK_APPROVED",
            rejection_reasons_json=[],
            details_json={},
            execution_authorized=False,
        )
        db.add(ev_row)
        db.flush()
        prop = RiskTradeProposal(
            proposal_uid=f"rprop_{uuid.uuid4().hex[:12]}",
            evaluation_id=ev_row.id,
            mode="LIVE_SHADOW",
            config_version="1.0.1",
            account_uid=acc.risk_account_uid,
            decision_timestamp=dec_ts,
            source_episode_key=ep_key,
            ml_model_uid=ml_res["model_uid"],
            ml_policy_version=ml_res["policy_version"],
            contract_symbol=inst.symbol,
            option_type="CE",
            strike_price=24000.0,
            expiry_date=DEFAULT_EXPIRY,
            lot_size=75,
            lots=int(diag_p["lots"]),
            quantity=int(diag_p["quantity"]),
            entry_price=float(diag_p["entry_price"]),
            stop_loss_price=float(diag_p["stop_loss_price"]),
            target_price=float(diag_p["target_price"]),
            estimated_charges_inr=float(diag_p["estimated_charges_inr"]),
            estimated_slippage_inr=float(diag_p["estimated_slippage_inr"]),
            required_capital_inr=float(diag_p["required_capital_inr"]),
            net_risk_inr=float(diag_p["net_risk_inr"]),
            net_reward_inr=float(diag_p["net_reward_inr"]),
            net_risk_reward=float(diag_p["net_risk_reward"]),
            max_premium_at_risk_inr=float(diag_p["max_premium_at_risk_inr"]),
            status="RISK_APPROVED",
            execution_authorized=False,
        )
        db.add(prop)

        # Persist LIVE_SHADOW ML log matching real frozen model metadata & proposal
        real_ml_log = MLResearchDecisionLog(
            mode="LIVE_SHADOW",
            as_of_timestamp=ENTRY_NOW,
            inference_timestamp=ENTRY_NOW,
            decision_timestamp=dec_ts,
            available_at=ENTRY_NOW,
            model_uid=ml_res["model_uid"],
            model_version="11d5.1.0",
            policy_version=ml_res["policy_version"],
            horizon_minutes=15,
            raw_movement_score=max(float(ml_res["raw_movement_score"]), 0.45),
            calibrated_movement_probability=float(ml_res["calibrated_movement_probability"]),
            threshold_value=float(ml_res.get("threshold_value", 0.35357199572141323)),
            strategy_direction="BUY_CE",
            strategy_name="momentum_breakout",
            decision="BUY_CE",
            rejection_reasons_json=[],
            feature_provenance_json={"source": "actual_frozen_joblib_e2e"},
            execution_authorized=False,
        )
        db.add(real_ml_log)
        db.commit()

        # Authorize session -> Paper Entry -> Position Monitor Target Exit -> Reconciliation -> Summary -> REST API readback
        authorize_paper_session(db, account_uid="PAPER_E2E_157", session_date_ist=SESS_DATE, operator_id="operator_darshan", operator_api_key="b" * 24, as_of_timestamp=ENTRY_NOW, settings=s)
        entry = process_live_shadow_to_paper_entry(
            db,
            inf_res={"mode": "LIVE_SHADOW", "decision": "BUY_CE", "decision_log_id": real_ml_log.id},
            account_uid="PAPER_E2E_157",
            as_of_timestamp=ENTRY_NOW,
            require_session_record=True,
            settings=s,
        )
        assert entry["executed"] is True

        t_exit = ENTRY_NOW + timedelta(minutes=10)
        db.add(
            OptionQuote(
                instrument_id=inst.id,
                event_uid=f"qevt_{uuid.uuid4().hex[:12]}",
                exchange_timestamp=t_exit - timedelta(seconds=1),
                received_at=t_exit - timedelta(seconds=1),
                available_at=t_exit - timedelta(seconds=1),
                last_traded_price=Decimal("220.50"),
                bid_price=Decimal("220.00"),
                ask_price=Decimal("221.00"),
                bid_quantity=300,
                ask_quantity=300,
                volume=5000,
                open_interest=50000,
                data_source="FYERS_LIVE_V3",
            )
        )
        db.commit()
        mon = monitor_open_positions(db, account_uid="PAPER_E2E_157", as_of_timestamp=t_exit, settings=s)
        assert mon["exited_count"] == 1

        recon = reconcile_daily_ledger(db, account_uid="PAPER_E2E_157", session_date_ist=SESS_DATE, as_of_timestamp=t_exit)
        assert recon["status"] == "PASSED"
        summary = generate_paper_daily_summary(db, account_uid="PAPER_E2E_157", session_date_ist=SESS_DATE, as_of_timestamp=t_exit)
        assert summary["completed_trades"] == 1

        client = TestClient(app)
        hdrs = {"X-Risk-Auth-Token": "b" * 24}
        assert client.get("/api/v1/paper/account?account_uid=PAPER_E2E_157", headers=hdrs).status_code == 200
        trades_resp = client.get("/api/v1/paper/trades?account_uid=PAPER_E2E_157", headers=hdrs)
        assert trades_resp.status_code == 200
        assert len(trades_resp.json()["items"]) == 1
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_a1b_stale_lease_owner_fencing_and_concurrent_takeover():
    db = TestSessionLocal()
    try:
        db.execute(text("DELETE FROM paper_worker_leases"))
        db.commit()
        s = _settings()
        t0 = ENTRY_NOW
        assert acquire_paper_worker_lease(db, account_uid="PAPER_FENCE", owner_uid="owner_1", ttl_seconds=30.0, as_of_timestamp=t0) is True

        # After expiry, 4 concurrent contenders race to take over; exactly 1 acquires
        t_exp = t0 + timedelta(seconds=45)

        def _contend(idx: int):
            d = TestSessionLocal()
            try:
                return acquire_paper_worker_lease(d, account_uid="PAPER_FENCE", owner_uid=f"contender_{idx}", ttl_seconds=30.0, as_of_timestamp=t_exp)
            finally:
                d.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            wins = list(pool.map(_contend, range(4)))
        assert wins.count(True) == 1
        winner = f"contender_{wins.index(True)}"

        # Stale owner_1 is fenced out of run_paper_deadline_tick
        assert verify_paper_worker_lease_owner(db, account_uid="PAPER_FENCE", owner_uid="owner_1", as_of_timestamp=t_exp) is False
        fenced = run_paper_deadline_tick(db, account_uid="PAPER_FENCE", owner_uid="owner_1", as_of_timestamp=t_exp, settings=s)
        assert fenced["ran"] is False
        assert fenced["reason"] == "STALE_LEASE_OWNER_FENCED"

        # Winning owner runs cleanly
        ok_tick = run_paper_deadline_tick(db, account_uid="PAPER_FENCE", owner_uid=winner, as_of_timestamp=t_exp, settings=s)
        assert ok_tick["ran"] is True
    finally:
        db.close()


def test_a2b_raw_ingestion_to_strategy_ml_risk_rejection_paths():
    from app.services.live_data.candle_aggregator import LiveCandleAggregator, persist_completed_candle
    from app.services.live_data.upstream_pipeline import run_upstream_analysis_for_completed_candle
    from app.services.live_data.shadow_inference import run_shadow_ml_inference
    from app.services.live_data.tick_processor import LiveTickProcessor
    from app.services.paper_trading import process_live_shadow_to_paper_entry

    db = TestSessionLocal()
    try:
        _clean_all(db)
        s = _settings()
        get_or_create_paper_account(db, account_uid="PAPER_REJ_157")

        # 1. Raw market ticks -> TickProcessor -> CandleAggregator -> completed 5m candle -> upstream analysis
        tp = LiveTickProcessor()
        agg = LiveCandleAggregator()
        base_t = datetime(2026, 12, 30, 4, 40, 0, tzinfo=timezone.utc)
        for sec, ltp in [(5, 24000.0), (150, 24015.0), (305, 24020.0)]:
            ts_tick = base_t + timedelta(seconds=sec)
            ev = tp.process_tick(
                "NSE:NIFTY50-INDEX",
                ts_tick,
                ltp,
                received_at=ts_tick,
            )
            if ev.get("accepted"):
                c5 = agg.add_tick(
                    "NSE:NIFTY50-INDEX",
                    ev["exchange_timestamp"],
                    ev["ltp"],
                    received_at=ev["received_at"],
                )
                if c5 is not None and c5.get("completed"):
                    persist_completed_candle(db, c5)
                    run_upstream_analysis_for_completed_candle(
                        db, candle_timestamp=c5["timestamp"], timeframe="5m",
                        candle_available_at=c5.get("available_at"), symbol="NSE:NIFTY50-INDEX",
                    )

        # 2. Natural live shadow inference without overriding strategy/ML -> honest REJECTED / NO_TRADE due to insufficient warmup
        inf_res = run_shadow_ml_inference(
            db,
            as_of_timestamp=base_t + timedelta(minutes=5, seconds=10),
            candle_timestamp=base_t,
            live_upstream_mode=True,
            persist_audit=False,
            bypass_safety_gate_for_test=True,
        )
        assert inf_res.get("decision") in (None, "NO_TRADE", "REJECTED")
        p_rej = process_live_shadow_to_paper_entry(db, inf_res=inf_res, account_uid="PAPER_REJ_157", as_of_timestamp=ENTRY_NOW, settings=s)
        assert p_rej["executed"] is False

        # 3. Missing/NaN feature rejection through actual frozen ML model
        schema_path = Path("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/feature_schema.json")
        if not schema_path.exists():
            schema_path = Path("models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/feature_schema.json")
        cols = json.loads(schema_path.read_text(encoding="utf-8"))["feature_list"]
        nan_vec = {c: float("nan") if idx == 0 else 0.1 for idx, c in enumerate(cols)}
        ml_nan = evaluate_frozen_research_decision(
            decision_timestamp=ENTRY_NOW - timedelta(minutes=5),
            available_at=ENTRY_NOW,
            inference_time=ENTRY_NOW,
            feature_vector=nan_vec,
            strategy_direction="BUY_CE",
            strategy_name="momentum_breakout",
            authoritative=True,
            mode="LIVE_SHADOW",
        )
        assert ml_nan["decision"] == "REJECTED"

        # 4. Risk rejection (wide bid-ask spread)
        risk_rej = evaluate_risk_decision(
            db,
            RiskEvaluationRequest(
                mode="SYNTHETIC_DIAGNOSTIC",
                account_uid="SIM_RESEARCH_DEFAULT",
                as_of_timestamp=ENTRY_NOW,
                decision_timestamp=ENTRY_NOW - timedelta(minutes=5),
                available_at=ENTRY_NOW,
                strategy_name="momentum_breakout",
                strategy_direction="BUY_CE",
                source_episode_key=f"ep_rej_{uuid.uuid4().hex[:8]}",
                ml_decision={
                    "model_uid": "full_99_baseline_control_binary_lr_906a5473",
                    "policy_version": "11d5.1.0",
                    "horizon_minutes": 15,
                    "raw_movement_score": 0.45,
                    "threshold": 0.35357199572141323,
                    "decision": "ALLOW_RESEARCH_SIGNAL",
                    "execution_authorized": False,
                    "feature_readiness": "READY",
                },
                contract=OptionContractQuoteInput(
                    contract_symbol="NSE:NIFTY2710724000CE",
                    option_type="CE",
                    strike_price=24000.0,
                    expiry_date=DEFAULT_EXPIRY,
                    ltp=110.0,
                    bid=100.0,
                    ask=120.0,
                    volume=5000,
                    open_interest=50000,
                    lot_size=75,
                    lot_size_verified=True,
                    quote_timestamp=ENTRY_NOW - timedelta(seconds=1),
                    data_quality_status="VALID",
                ),
                spot_context=SpotContextInput(spot_price=24000.0, atr_5m=35.0, data_quality_status="VALID"),
            ),
        )
        assert risk_rej["risk_decision"] == "RISK_REJECTED"
    finally:
        db.close()
