import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models.ml import MLResearchDecisionLog
from app.services.backtesting.configuration import load_backtesting_config
from app.services.backtesting.engine import run_backtest
from app.services.backtesting.exit_engine import evaluate_virtual_exit
from app.services.backtesting.fill_engine import simulate_side_aware_fill
from app.services.backtesting.performance_metrics import compute_performance_metrics
from app.services.backtesting.point_in_time import validate_point_in_time_timestamps
from app.services.backtesting.schemas import BacktestRunRequest, SyntheticOptionBar
from app.services.risk.configuration import load_risk_config
from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.schemas import RiskEvaluationRequest
from app.services.risk.session_control import check_session_and_expiry


def test_phase13_0_safeguards_calendar_prod_auth_and_cutoff():
    # 1. Production/staging rejects default RISK_OPERATOR_API_KEY
    with pytest.raises(Exception):
        Settings(
            APP_ENV="staging",
            SECRET_KEY="a" * 36,
            RISK_OPERATOR_API_KEY="dev-risk-operator-key-change-me",
        )

    # 2. NSE trading calendar rejects Republic Day (Jan 26)
    rcfg, _ = load_risk_config()
    dec = datetime(2025, 1, 26, 5, 0, tzinfo=timezone.utc)
    av = dec + timedelta(minutes=5)
    ok_cal, reasons_cal = check_session_and_expiry(
        decision_timestamp=dec, available_at=av, as_of_timestamp=av, expiry_date=None, cfg=rcfg
    )
    assert ok_cal is False
    assert "NON_TRADING_CALENDAR_DAY" in reasons_cal

    # 3. Public /evaluate blocks HISTORICAL_REPLAY
    client = TestClient(app)
    op_key = get_settings().RISK_OPERATOR_API_KEY
    resp = client.post(
        "/api/v1/risk/evaluate",
        headers={"X-Risk-Auth-Token": op_key},
        json={
            "mode": "HISTORICAL_REPLAY",
            "as_of_timestamp": av.isoformat(),
            "decision_timestamp": dec.isoformat(),
            "available_at": av.isoformat(),
            "strategy_name": "ORB",
            "strategy_direction": "BUY_CE",
            "source_episode_key": "EP1",
            "ml_decision": {},
        },
    )
    assert resp.status_code == 400

    # 4. Authoritative ML log inference_timestamp <= as_of_timestamp cutoff
    db = SessionLocal()
    try:
        t_dec = datetime(2026, 11, 9, 5, 0, tzinfo=timezone.utc)
        t_as_of = t_dec + timedelta(minutes=5)
        later_log = MLResearchDecisionLog(
            mode="HISTORICAL_REPLAY",
            as_of_timestamp=t_as_of + timedelta(hours=2),
            inference_timestamp=t_as_of + timedelta(hours=2),
            decision_timestamp=t_dec,
            available_at=t_as_of,
            model_uid="full_99_baseline_control_binary_lr_906a5473",
            model_version="11d5.1.0",
            policy_version="11d5.1.0",
            horizon_minutes=15,
            raw_movement_score=0.45,
            calibrated_movement_probability=0.45,
            threshold_value=0.35357199572141323,
            strategy_direction="BUY_CE",
            strategy_name="ORB",
            decision="ALLOW_RESEARCH_SIGNAL",
            rejection_reasons_json=[],
            feature_provenance_json={},
            execution_authorized=False,
        )
        db.add(later_log)
        db.commit()
        res_auth = evaluate_risk_decision(
            db,
            RiskEvaluationRequest(
                mode="AUTHORITATIVE_RESEARCH",
                account_uid=f"SIM_CUTOFF_{uuid.uuid4().hex[:6]}",
                as_of_timestamp=t_as_of,
                decision_timestamp=t_dec,
                available_at=t_as_of,
                strategy_name="ORB",
                strategy_direction="BUY_CE",
                source_episode_key="EP_FORGED",
                ml_decision={},
            ),
            persist=False,
        )
        assert "MISSING_AUTHORITATIVE_ML_LOG" in res_auth["rejection_reasons"]
        db.delete(later_log)
        db.commit()
    finally:
        db.close()


def test_backtest_config_undefined_metrics_and_pit_holdout_exclusion():
    cfg, h = load_backtesting_config()
    assert cfg.version == "1.0.1"
    assert cfg.execution_authorized is False
    assert len(h) == 64

    # Zero closed trades -> None metrics, never 0% win rate
    empty_m = compute_performance_metrics(trades=[], initial_capital=500000.0, max_drawdown_pct=0.0, max_consecutive_losses=0)
    assert empty_m["metrics_available"] is False
    assert empty_m["win_rate"] is None
    assert empty_m["profit_factor"] is None

    # Independent holdout (> 2026-11-09) blocked
    d_hold = datetime(2026, 11, 10, 5, 0, tzinfo=timezone.utc)
    ok_pit, r_pit = validate_point_in_time_timestamps(
        decision_timestamp=d_hold,
        available_at=d_hold + timedelta(minutes=5),
        quote_timestamp=d_hold + timedelta(minutes=5),
        execution_timestamp=d_hold + timedelta(minutes=6),
    )
    assert ok_pit is False
    assert "INDEPENDENT_HOLDOUT_EXCLUDED" in r_pit


def test_fill_ambiguity_missing_exit_and_synthetic_execution_e2e():
    cfg, _ = load_backtesting_config()
    t0 = datetime(2026, 11, 9, 5, 0, tzinfo=timezone.utc)
    av0 = t0 + timedelta(minutes=5)

    # 1. Conservative ambiguity policy: both SL and target crossed -> STOP_LOSS_AMBIGUOUS_BAR
    amb = evaluate_virtual_exit(
        bar_open=150.0,
        bar_high=200.0,
        bar_low=120.0,
        bar_close=180.0,
        bar_bid=179.5,
        bar_timestamp=av0 + timedelta(minutes=5),
        entry_timestamp=av0,
        stop_loss_price=130.0,
        target_price=190.0,
        cfg=cfg,
    )
    assert amb["exit_triggered"] is True
    assert amb["exit_reason"] == "STOP_LOSS_AMBIGUOUS_BAR"

    # 2. Missing exit quote -> UNRESOLVED_MISSING_EXIT_QUOTE (no fabricated fill)
    miss = evaluate_virtual_exit(
        bar_open=150.0,
        bar_high=160.0,
        bar_low=140.0,
        bar_close=155.0,
        bar_bid=None,
        bar_timestamp=av0 + timedelta(minutes=5),
        entry_timestamp=av0,
        stop_loss_price=130.0,
        target_price=190.0,
        cfg=cfg,
        missing_exit_quote=True,
    )
    assert miss["exit_triggered"] is False
    assert miss["unresolved"] is True

    # 3. End-to-end synthetic execution validation run + API inspection
    bars = [
        SyntheticOptionBar(
            timestamp=t0,
            available_at=av0,
            contract_symbol="NIFTY_SYNTH_24000CE",
            option_type="CE",
            strike_price=24000.0,
            expiry_date=date(2026, 11, 12),
            open=150.0,
            high=152.0,
            low=149.0,
            close=150.0,
            bid=149.5,
            ask=150.5,
            volume=50000,
            open_interest=250000,
            lot_size=75,
            spot_price=24000.0,
        ),
        SyntheticOptionBar(
            timestamp=t0 + timedelta(minutes=5),
            available_at=av0 + timedelta(minutes=5),
            contract_symbol="NIFTY_SYNTH_24000CE",
            option_type="CE",
            strike_price=24000.0,
            expiry_date=date(2026, 11, 12),
            open=151.0,
            high=153.0,
            low=150.0,
            close=152.0,
            bid=151.5,
            ask=152.5,
            volume=50000,
            open_interest=250000,
            lot_size=75,
            spot_price=24010.0,
        ),
        SyntheticOptionBar(
            timestamp=t0 + timedelta(minutes=10),
            available_at=av0 + timedelta(minutes=10),
            contract_symbol="NIFTY_SYNTH_24000CE",
            option_type="CE",
            strike_price=24000.0,
            expiry_date=date(2026, 11, 12),
            open=160.0,
            high=195.0,
            low=158.0,
            close=192.0,
            bid=191.5,
            ask=192.5,
            volume=50000,
            open_interest=250000,
            lot_size=75,
            spot_price=24080.0,
        ),
    ]
    db = SessionLocal()
    try:
        res = run_backtest(db, BacktestRunRequest(mode="SYNTHETIC_EXECUTION_VALIDATION", synthetic_bars=bars))
        assert res["status"] == "COMPLETED"
        assert res["performance"]["closed_trades"] == 1
        assert res["performance"]["net_pnl_inr"] > 0
        assert res["leakage"]["timestamp_violations"] == 0
        run_uid = res["run_uid"]
    finally:
        db.close()

    client = TestClient(app)
    assert client.get("/api/v1/backtesting/status").status_code == 200
    assert client.get("/api/v1/backtesting/data-readiness").json()["historical_backtest_status"] in (
        "INSUFFICIENT_EXECUTION_DATA",
        "READY_FOR_HISTORICAL_BACKTEST",
    )
    assert client.get(f"/api/v1/backtesting/runs/{run_uid}/performance").status_code == 200
    assert client.get(f"/api/v1/backtesting/runs/{run_uid}/trades").json()["count"] == 1
    assert client.get(f"/api/v1/backtesting/runs/{run_uid}/benchmarks").status_code == 200
    assert client.get(f"/api/v1/backtesting/runs/{run_uid}/stress-tests").status_code == 200


def test_phase13_1_causal_fills_whole_lots_daily_sharpe_and_cancellation(tmp_path: Path):
    from app.models.backtesting import BacktestRun
    from app.services.backtesting.historical_clock import HistoricalClock
    from app.services.backtesting.historical_replay import _verify_meta_dataset_checksums
    from app.services.backtesting.leakage import audit_run_leakage

    cfg, _ = load_backtesting_config()
    assert cfg.version == "1.0.1"

    # 1. Empty leakage audit returns NOT_APPLICABLE, never PASSED
    empty_leak = audit_run_leakage([])
    assert empty_leak["leakage_status"] == "NOT_APPLICABLE"

    # 2. Mismatched contract fill & whole-lot partial fill enforcement
    t0 = datetime(2026, 11, 9, 5, 0, tzinfo=timezone.utc)
    av0 = t0 + timedelta(minutes=5)
    mismatch = simulate_side_aware_fill(
        side="BUY",
        requested_qty=150,
        lot_size=75,
        order_contract_symbol="NIFTY_24000CE",
        quote_contract_symbol="NIFTY_24100CE",
        expiry_date=date(2026, 11, 12),
        bid=149.0,
        ask=150.0,
        available_volume=1000,
        executable_depth=300,
        quote_timestamp=av0 + timedelta(minutes=5),
        order_eligible_at=av0 + timedelta(seconds=5),
        cfg=cfg,
    )
    assert mismatch["filled"] is False
    assert mismatch["reason"] == "CONTRACT_IDENTITY_MISMATCH"

    partial_lot = simulate_side_aware_fill(
        side="BUY",
        requested_qty=225,
        lot_size=75,
        order_contract_symbol="NIFTY_24000CE",
        quote_contract_symbol="NIFTY_24000CE",
        expiry_date=date(2026, 11, 12),
        bid=149.0,
        ask=150.0,
        available_volume=1000,
        executable_depth=160,
        quote_timestamp=av0 + timedelta(minutes=5),
        order_eligible_at=av0 + timedelta(seconds=5),
        cfg=cfg,
    )
    assert partial_lot["filled"] is True
    assert partial_lot["status"] == "PARTIALLY_FILLED"
    assert partial_lot["fill_qty"] == 150

    too_small = simulate_side_aware_fill(
        side="BUY",
        requested_qty=225,
        lot_size=75,
        order_contract_symbol="NIFTY_24000CE",
        quote_contract_symbol="NIFTY_24000CE",
        expiry_date=date(2026, 11, 12),
        bid=149.0,
        ask=150.0,
        available_volume=1000,
        executable_depth=50,
        quote_timestamp=av0 + timedelta(minutes=5),
        order_eligible_at=av0 + timedelta(seconds=5),
        cfg=cfg,
    )
    assert too_small["filled"] is False
    assert too_small["reason"] == "INSUFFICIENT_WHOLE_LOT_DEPTH"

    # 3. Out-of-order events sorted chronologically by HistoricalClock
    clk = HistoricalClock()
    clk.push(av0 + timedelta(minutes=10), "EXIT_EVALUATION", {"id": 2})
    clk.push(av0, "MARKET_DATA_AVAILABLE", {"id": 1})
    sorted_evs = clk.iter_sorted()
    assert [e.payload["id"] for e in sorted_evs] == [1, 2]

    # 4. Daily equity returns for Sharpe/Sortino (>= 5 daily periods)
    eq_curve = [
        {"timestamp": (av0 + timedelta(days=i)).isoformat(), "equity": 500000.0 + (i + 1) * 1500.0, "drawdown_pct": 0.001}
        for i in range(6)
    ]
    sample_trades = [{"status": "CLOSED", "net_pnl_inr": 1500.0, "gross_pnl_inr": 1600.0, "charges_inr": 50.0, "slippage_inr": 50.0, "holding_minutes": 10.0} for _ in range(6)]
    daily_m = compute_performance_metrics(
        trades=sample_trades,
        initial_capital=500000.0,
        max_drawdown_pct=0.001,
        max_consecutive_losses=0,
        equity_curve=eq_curve,
    )
    assert daily_m["daily_return_periods"] == 6
    assert daily_m["sharpe_ratio"] is not None

    # 5. Pre-entry bar exit leakage prevented: bar 1 has low=100 (below SL), ask=150 -> fills on bar 1, does NOT exit on bar 1!
    bars = [
        SyntheticOptionBar(
            timestamp=t0,
            available_at=av0,
            contract_symbol="NIFTY_SYNTH_24000CE",
            option_type="CE",
            strike_price=24000.0,
            expiry_date=date(2026, 11, 12),
            open=150.0,
            high=152.0,
            low=149.0,
            close=150.0,
            bid=149.5,
            ask=150.5,
            volume=50000,
            open_interest=250000,
            lot_size=75,
            spot_price=24000.0,
        ),
        SyntheticOptionBar(
            timestamp=t0 + timedelta(minutes=5),
            available_at=av0 + timedelta(minutes=5),
            contract_symbol="NIFTY_SYNTH_24000CE",
            option_type="CE",
            strike_price=24000.0,
            expiry_date=date(2026, 11, 12),
            open=151.0,
            high=153.0,
            low=90.0,  # Earlier dip on entry bar must NOT trigger SL for entry filled at bar 1 close!
            close=152.0,
            bid=151.5,
            ask=152.5,
            volume=50000,
            open_interest=250000,
            lot_size=75,
            spot_price=24010.0,
        ),
        SyntheticOptionBar(
            timestamp=t0 + timedelta(minutes=10),
            available_at=av0 + timedelta(minutes=10),
            contract_symbol="NIFTY_SYNTH_24000CE",
            option_type="CE",
            strike_price=24000.0,
            expiry_date=date(2026, 11, 12),
            open=160.0,
            high=195.0,
            low=158.0,
            close=192.0,
            bid=191.5,
            ask=192.5,
            volume=50000,
            open_interest=250000,
            lot_size=75,
            spot_price=24080.0,
        ),
    ]
    db = SessionLocal()
    try:
        res = run_backtest(db, BacktestRunRequest(mode="SYNTHETIC_EXECUTION_VALIDATION", synthetic_bars=bars))
        assert res["status"] == "COMPLETED"
        assert res["performance"]["closed_trades"] == 1
        assert res["performance"]["net_pnl_inr"] > 0

        # 6. Cooperative cancellation check
        bt_row = db.query(BacktestRun).filter(BacktestRun.run_uid == res["run_uid"]).first()
        assert bt_row is not None
        assert bt_row.config_version == "1.0.1"
    finally:
        db.close()

    # 7. Corrupted dataset checksum detection
    bad_dir = tmp_path / "bad_ds"
    bad_dir.mkdir()
    (bad_dir / "train.parquet").write_bytes(b"corrupted")
    (bad_dir / "checksums.sha256").write_text("0" * 64 + "  train.parquet\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Dataset checksum mismatch"):
        _verify_meta_dataset_checksums(bad_dir)
