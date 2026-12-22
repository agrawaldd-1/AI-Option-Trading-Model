import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig, load_risk_config
from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.kill_switch import reset_kill_switch, trigger_kill_switch_halt
from app.services.risk.position_sizing import compute_position_sizing
from app.services.risk.schemas import OptionContractQuoteInput, RiskEvaluationRequest, SpotContextInput
from app.services.risk.transaction_costs import estimate_round_trip_transaction_costs


def _valid_ml() -> dict:
    return {
        "model_uid": "full_99_baseline_control_binary_lr_906a5473",
        "policy_version": "11d5.1.0",
        "horizon_minutes": 15,
        "decision": "ALLOW_RESEARCH_SIGNAL",
        "raw_movement_score": 0.42,
        "threshold_value": 0.35357199572141323,
        "authoritative": True,
        "diagnostic_only": False,
        "execution_authorized": False,
    }


def _valid_contract(**overrides) -> OptionContractQuoteInput:
    data = {
        "contract_symbol": "NIFTY_SYNTH_24000CE",
        "option_type": "CE",
        "strike_price": 24000.0,
        "expiry_date": date(2026, 11, 12),
        "ltp": 150.0,
        "bid": 149.5,
        "ask": 150.5,
        "volume": 50000,
        "open_interest": 250000,
        "lot_size": 75,
        "lot_size_verified": True,
        "is_eod_only": False,
        "data_quality_status": "VALID",
    }
    data.update(overrides)
    return OptionContractQuoteInput(**data)


def _valid_spot(**overrides) -> SpotContextInput:
    data = {
        "spot_price": 24000.0,
        "atr_5m": 25.0,
        "swing_low": 23940.0,
        "swing_high": 24100.0,
        "structure_invalidation_level": 23950.0,
        "support_level": 23900.0,
        "resistance_level": 24120.0,
        "liquidity_zone_target": 24150.0,
        "delta_estimate": 0.5,
        "data_quality_status": "VALID",
    }
    data.update(overrides)
    return SpotContextInput(**data)


def _valid_req(**overrides) -> RiskEvaluationRequest:
    dec_ts = datetime(2026, 11, 9, 5, 0, tzinfo=timezone.utc)  # 10:30 IST
    av_ts = dec_ts + timedelta(minutes=5)
    data = {
        "mode": "SYNTHETIC_DIAGNOSTIC",
        "account_uid": "SIM_TEST_ACCT",
        "as_of_timestamp": av_ts,
        "decision_timestamp": dec_ts,
        "available_at": av_ts,
        "strategy_name": "ORB_BREAKOUT",
        "strategy_direction": "BUY_CE",
        "source_episode_key": f"EP_{datetime.now(timezone.utc).timestamp()}",
        "ml_decision": _valid_ml(),
        "contract": _valid_contract(),
        "spot_context": _valid_spot(),
    }
    data.update(overrides)
    return RiskEvaluationRequest(**data)


def test_risk_config_validation_rejects_invalid_and_live_enabled(tmp_path: Path):
    cfg, h = load_risk_config()
    assert cfg.version == "1.0.0"
    assert cfg.live_trading_enabled is False
    assert cfg.execution_authorized is False
    assert len(h) == 64

    bad_yaml = tmp_path / "bad_risk.yaml"
    bad_yaml.write_text("version: '1.0'\nlive_trading_enabled: true\n", encoding="utf-8")
    with pytest.raises(Exception):
        load_risk_config(bad_yaml)


def test_transaction_costs_sizing_zero_lots_and_net_rr():
    cfg, _ = load_risk_config()
    tc = estimate_round_trip_transaction_costs(entry_price=150.0, exit_price=210.0, quantity=75, cfg=cfg)
    assert tc["estimated_only"] is True
    assert tc["total_estimated_charges_inr"] > 40.0

    acct = RiskCapitalAccount(
        account_uid="SIM_SIZING",
        config_version="1.0.0",
        initial_capital=500000.0,
        available_cash=500000.0,
        reserved_capital=0.0,
        used_capital=0.0,
        total_equity=500000.0,
        max_equity=500000.0,
        daily_realized_pnl=0.0,
    )
    ok, reasons, sz = compute_position_sizing(
        acct=acct, entry_price=150.0, stop_loss_price=120.0, target_price=210.0, lot_size=75, cfg=cfg
    )
    assert ok is True
    assert reasons == []
    assert sz["permissible_lots"] >= 1
    assert sz["quantity"] == sz["permissible_lots"] * 75
    assert sz["max_premium_at_risk_inr"] > sz["estimated_charges"]["total_estimated_charges_inr"]

    # Zero permissible lots when capital is too small
    tiny_acct = RiskCapitalAccount(
        account_uid="SIM_TINY",
        config_version="1.0.0",
        initial_capital=5000.0,
        available_cash=5000.0,
        reserved_capital=0.0,
        used_capital=0.0,
        total_equity=5000.0,
        max_equity=5000.0,
        daily_realized_pnl=0.0,
    )
    ok_t, r_t, sz_t = compute_position_sizing(
        acct=tiny_acct, entry_price=150.0, stop_loss_price=120.0, target_price=210.0, lot_size=75, cfg=cfg
    )
    assert ok_t is False
    assert "ZERO_PERMISSIBLE_LOTS" in r_t
    assert sz_t["permissible_lots"] == 0


def test_risk_engine_rejections_and_kill_switch_priority():
    db = SessionLocal()
    try:
        acct_uid = "SIM_TEST_REJ"
        ep_ok = f"EP_OK_{uuid.uuid4().hex[:8]}"
        # 1. Valid synthetic approval
        res_ok = evaluate_risk_decision(db, _valid_req(account_uid=acct_uid, source_episode_key=ep_ok))
        assert res_ok["risk_decision"] == "RISK_APPROVED"
        assert res_ok["execution_authorized"] is False
        assert res_ok["proposal"] is not None

        # 2. Duplicate episode prevention
        res_dup = evaluate_risk_decision(db, _valid_req(account_uid=acct_uid, source_episode_key=ep_ok))
        assert res_dup["duplicate_episode_reused"] is True

        # 3. EOD contract, unverified lot size, excessive spread, malformed price
        res_bad_c = evaluate_risk_decision(
            db,
            _valid_req(
                account_uid=acct_uid,
                source_episode_key="EP_BAD_C",
                contract=_valid_contract(is_eod_only=True, lot_size_verified=False, ask=200.0, bid=100.0),
            ),
        )
        assert res_bad_c["risk_decision"] == "RISK_REJECTED"
        assert "EOD_OPTION_PRICE_NOT_EXECUTABLE_INTRADAY" in res_bad_c["rejection_reasons"]
        assert "UNVERIFIED_CONTRACT_LOT_SIZE" in res_bad_c["rejection_reasons"]
        assert "EXCESSIVE_BID_ASK_SPREAD" in res_bad_c["rejection_reasons"]

        # 4. Future data leakage & diagnostic ML in AUTHORITATIVE_RESEARCH mode
        dec_ts = datetime(2026, 11, 9, 5, 0, tzinfo=timezone.utc)
        res_leak = evaluate_risk_decision(
            db,
            _valid_req(
                mode="AUTHORITATIVE_RESEARCH",
                account_uid=acct_uid,
                source_episode_key="EP_LEAK",
                as_of_timestamp=dec_ts + timedelta(minutes=2),
                ml_decision={**_valid_ml(), "diagnostic_only": True, "authoritative": False},
            ),
        )
        assert res_leak["risk_decision"] == "RISK_REJECTED"
        assert "LOOKAHEAD_TIMESTAMP_VIOLATION" in res_leak["rejection_reasons"]
        assert "DIAGNOSTIC_OR_UNAUTHORIZED_ML_INPUT" in res_leak["rejection_reasons"]

        # 5. Session cutoff & expiry day restriction
        after_cutoff = datetime(2026, 11, 12, 9, 35, tzinfo=timezone.utc)  # 15:05 IST on expiry date
        res_sess = evaluate_risk_decision(
            db,
            _valid_req(
                account_uid=acct_uid,
                source_episode_key="EP_SESS",
                decision_timestamp=after_cutoff - timedelta(minutes=5),
                available_at=after_cutoff,
                as_of_timestamp=after_cutoff,
            ),
        )
        assert res_sess["risk_decision"] == "RISK_REJECTED"
        assert "AFTER_ENTRY_CUTOFF" in res_sess["rejection_reasons"]
        assert "EXPIRY_DAY_TRADING_DISALLOWED" in res_sess["rejection_reasons"]

        # 6. Kill switch overrides everything
        trigger_kill_switch_halt(
            db, account_uid=acct_uid, new_state="MANUAL_HALT", reason="Test halt", authorized_by="TEST_OWNER"
        )
        res_ks = evaluate_risk_decision(db, _valid_req(account_uid=acct_uid, source_episode_key="EP_KS"))
        assert res_ks["risk_decision"] == "RISK_REJECTED"
        assert "KILL_SWITCH_MANUAL_HALT" in res_ks["rejection_reasons"]
        reset_kill_switch(db, account_uid=acct_uid, reason="Test reset", authorized_by="TEST_OWNER")
    finally:
        db.close()


def test_risk_api_auth_and_read_endpoints():
    client = TestClient(app)
    assert client.get("/api/v1/risk/status").status_code == 200
    assert client.get("/api/v1/risk/capital").status_code == 200
    assert client.get("/api/v1/risk/limits").status_code == 200
    assert client.get("/api/v1/risk/exposure").status_code == 200
    assert client.get("/api/v1/risk/kill-switch").status_code == 200

    # Sensitive endpoints reject missing/invalid X-Risk-Auth-Token
    unauth = client.post("/api/v1/risk/kill-switch/halt", json={"reason": "x", "authorized_by": "A"})
    assert unauth.status_code == 401

    secret = get_settings().SECRET_KEY
    auth_halt = client.post(
        "/api/v1/risk/kill-switch/halt",
        json={"account_uid": "SIM_API_AUTH", "reason": "API test halt", "authorized_by": "OWNER"},
        headers={"X-Risk-Auth-Token": secret},
    )
    assert auth_halt.status_code == 200
    assert auth_halt.json()["state"] == "MANUAL_HALT"
    assert auth_halt.json()["execution_authorized"] is False

    auth_reset = client.post(
        "/api/v1/risk/kill-switch/reset",
        json={"account_uid": "SIM_API_AUTH", "reason": "API test reset", "authorized_by": "OWNER"},
        headers={"X-Risk-Auth-Token": secret},
    )
    assert auth_reset.status_code == 200
    assert auth_reset.json()["state"] == "ACTIVE"
