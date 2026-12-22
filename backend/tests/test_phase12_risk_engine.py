import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models.risk import RiskCapitalAccount, RiskTradeEvaluation, RiskTradeProposal
from app.services.risk.configuration import load_risk_config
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
    av_ts = datetime(2026, 11, 9, 5, 5, tzinfo=timezone.utc)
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
        "quote_timestamp": av_ts,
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
    dec_ts = datetime(2026, 11, 9, 5, 0, tzinfo=timezone.utc)  # 10:30 IST (Monday)
    av_ts = dec_ts + timedelta(minutes=5)
    data = {
        "mode": "SYNTHETIC_DIAGNOSTIC",
        "account_uid": "SIM_TEST_ACCT",
        "as_of_timestamp": av_ts,
        "decision_timestamp": dec_ts,
        "available_at": av_ts,
        "strategy_name": "ORB_BREAKOUT",
        "strategy_direction": "BUY_CE",
        "source_episode_key": f"EP_{uuid.uuid4().hex[:8]}",
        "ml_decision": _valid_ml(),
        "contract": _valid_contract(),
        "spot_context": _valid_spot(),
    }
    data.update(overrides)
    return RiskEvaluationRequest(**data)


def test_risk_config_validation_rejects_unknown_keys_and_live_enabled(tmp_path: Path):
    cfg, h = load_risk_config()
    assert cfg.version == "1.0.1"
    assert cfg.live_trading_enabled is False
    assert cfg.execution_authorized is False
    assert len(h) == 64

    bad_yaml = tmp_path / "bad_risk.yaml"
    bad_yaml.write_text("version: '1.0.1'\nlive_trading_enabled: true\n", encoding="utf-8")
    with pytest.raises(Exception):
        load_risk_config(bad_yaml)

    # Unknown keys rejected
    unknown_key_yaml = Path(tmp_path / "unknown.yaml")
    orig_text = (Path(__file__).resolve().parents[2] / "configs" / "risk.yaml").read_text(encoding="utf-8") if (Path(__file__).resolve().parents[2] / "configs" / "risk.yaml").exists() else Path("/configs/risk.yaml").read_text(encoding="utf-8")
    unknown_key_yaml.write_text(orig_text + "\nunexpected_extra_key: 123\n", encoding="utf-8")
    with pytest.raises(Exception):
        load_risk_config(unknown_key_yaml)


def test_transaction_costs_sizing_unrealized_weekly_slippage_and_nan():
    cfg, _ = load_risk_config()
    tc = estimate_round_trip_transaction_costs(entry_price=150.0, exit_price=210.0, quantity=75, cfg=cfg)
    assert tc["estimated_only"] is True
    assert tc["total_estimated_charges_inr"] > 40.0

    # 1. Standard sizing reports stop_loss_risk_inr & full_premium_stress_exposure_inr separately
    acct = RiskCapitalAccount(
        account_uid="SIM_SIZING",
        config_version="1.0.1",
        initial_capital=500000.0,
        available_cash=500000.0,
        reserved_capital=0.0,
        used_capital=0.0,
        unrealized_pnl=0.0,
        total_equity=500000.0,
        max_equity=500000.0,
        daily_realized_pnl=0.0,
        weekly_realized_pnl=0.0,
    )
    ok, reasons, sz = compute_position_sizing(
        acct=acct, entry_price=150.0, stop_loss_price=120.0, target_price=210.0, lot_size=75, cfg=cfg
    )
    assert ok is True
    assert reasons == []
    assert sz["permissible_lots"] >= 1
    assert sz["stop_loss_risk_inr"] < sz["full_premium_stress_exposure_inr"]

    # 2. Unrealized losses & exhausted weekly budget -> ZERO_PERMISSIBLE_LOTS
    exhausted_weekly = RiskCapitalAccount(
        account_uid="SIM_WEEKLY",
        config_version="1.0.1",
        initial_capital=500000.0,
        available_cash=500000.0,
        reserved_capital=0.0,
        used_capital=0.0,
        unrealized_pnl=-5000.0,
        total_equity=500000.0,
        max_equity=500000.0,
        daily_realized_pnl=0.0,
        weekly_realized_pnl=-20000.0,  # -20k + -5k unrealized = -25k == 5% weekly limit
    )
    ok_w, r_w, _ = compute_position_sizing(
        acct=exhausted_weekly, entry_price=150.0, stop_loss_price=120.0, target_price=210.0, lot_size=75, cfg=cfg
    )
    assert ok_w is False
    assert "ZERO_PERMISSIBLE_LOTS" in r_w

    # 3. Insufficient cash after entry slippage
    tight_cash = RiskCapitalAccount(
        account_uid="SIM_SLIP_CASH",
        config_version="1.0.1",
        initial_capital=500000.0,
        available_cash=11260.0,  # Enough for 150*75=11250, NOT enough after 0.5% entry slippage + charges
        reserved_capital=0.0,
        used_capital=0.0,
        unrealized_pnl=0.0,
        total_equity=500000.0,
        max_equity=500000.0,
        daily_realized_pnl=0.0,
        weekly_realized_pnl=0.0,
    )
    ok_s, r_s, _ = compute_position_sizing(
        acct=tight_cash, entry_price=150.0, stop_loss_price=120.0, target_price=210.0, lot_size=75, cfg=cfg
    )
    assert ok_s is False
    assert "ZERO_PERMISSIBLE_LOTS" in r_s


def test_phase12_1_hardening_safeguards():
    db = SessionLocal()
    try:
        acct_uid = f"SIM_HARDEN_{uuid.uuid4().hex[:6]}"
        # 1. Synthetic diagnostic NEVER creates actionable proposals in DB
        ep_diag = f"EP_DIAG_{uuid.uuid4().hex[:8]}"
        res_diag = evaluate_risk_decision(db, _valid_req(account_uid=acct_uid, source_episode_key=ep_diag))
        assert res_diag["risk_decision"] == "RISK_APPROVED"
        assert res_diag["actionable"] is False
        assert res_diag["proposal"] is None
        assert res_diag["diagnostic_proposal"] is not None
        assert db.query(RiskTradeProposal).filter(RiskTradeProposal.source_episode_key == ep_diag).count() == 0

        # 2. Future & stale quote timestamps + NaN ML score rejected
        dec_ts = datetime(2026, 11, 9, 5, 0, tzinfo=timezone.utc)
        av_ts = dec_ts + timedelta(minutes=5)
        res_q = evaluate_risk_decision(
            db,
            _valid_req(
                account_uid=acct_uid,
                contract=_valid_contract(quote_timestamp=av_ts + timedelta(minutes=2)),
                ml_decision={**_valid_ml(), "raw_movement_score": float("nan")},
            ),
        )
        assert res_q["risk_decision"] == "RISK_REJECTED"
        assert "FUTURE_QUOTE_TIMESTAMP_VIOLATION" in res_q["rejection_reasons"]
        assert "NON_FINITE_ML_RAW_SCORE" in res_q["rejection_reasons"]

        # 3. Forged AUTHORITATIVE_RESEARCH request (no persisted DB ledger/ML log at 2026-11-09 05:00) fails closed
        res_forged = evaluate_risk_decision(
            db,
            _valid_req(mode="AUTHORITATIVE_RESEARCH", account_uid=acct_uid),
        )
        assert res_forged["risk_decision"] == "RISK_REJECTED"
        assert "MISSING_AUTHORITATIVE_ML_LOG" in res_forged["rejection_reasons"]

        # 4. Historical replay isolation: still runs cleanly even when operational account is halted
        trigger_kill_switch_halt(
            db, account_uid=acct_uid, new_state="MANUAL_HALT", reason="Operational halt", authorized_by="OWNER"
        )
        res_rep = evaluate_risk_decision(
            db,
            _valid_req(mode="HISTORICAL_REPLAY", account_uid=acct_uid, source_episode_key=f"EP_REP_{uuid.uuid4().hex[:6]}"),
        )
        assert res_rep["details"]["kill_switch_state"] == "ISOLATED_HISTORICAL_REPLAY"
        assert "KILL_SWITCH_MANUAL_HALT" not in res_rep["rejection_reasons"]
        reset_kill_switch(db, account_uid=acct_uid, reason="Reset", authorized_by="OWNER")
    finally:
        db.close()


def test_concurrent_duplicate_and_cross_account_isolation():
    ep_shared = f"EP_CONC_{uuid.uuid4().hex[:8]}"
    acct_a = f"SIM_A_{uuid.uuid4().hex[:6]}"
    acct_b = f"SIM_B_{uuid.uuid4().hex[:6]}"

    def _run_one(acct_uid: str) -> str:
        s = SessionLocal()
        try:
            r = evaluate_risk_decision(
                s,
                _valid_req(mode="HISTORICAL_REPLAY", account_uid=acct_uid, source_episode_key=ep_shared),
            )
            return r["evaluation_uid"]
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(_run_one, acct_a)
        f2 = ex.submit(_run_one, acct_a)
        f3 = ex.submit(_run_one, acct_b)
        u1, u2, u3 = f1.result(), f2.result(), f3.result()

    assert u1 == u2
    assert u1 != u3


def test_risk_api_dedicated_operator_auth_and_readonly_get():
    client = TestClient(app)
    uninit_acct = f"UNINIT_{uuid.uuid4().hex[:8]}"
    st = client.get(f"/api/v1/risk/status?account_uid={uninit_acct}")
    assert st.status_code == 200
    assert st.json()["account_initialized"] is False

    # SECRET_KEY is rejected as risk operator credential!
    secret_key = get_settings().SECRET_KEY
    bad_auth = client.post(
        "/api/v1/risk/kill-switch/halt",
        json={"account_uid": uninit_acct, "reason": "forged"},
        headers={"X-Risk-Auth-Token": secret_key},
    )
    assert bad_auth.status_code == 401

    op_key = get_settings().RISK_OPERATOR_API_KEY
    ok_halt = client.post(
        "/api/v1/risk/kill-switch/halt",
        json={"account_uid": uninit_acct, "reason": "verified halt"},
        headers={"X-Risk-Auth-Token": op_key},
    )
    assert ok_halt.status_code == 200
    assert ok_halt.json()["state"] == "MANUAL_HALT"
    assert ok_halt.json()["updated_by"] == get_settings().RISK_OPERATOR_ID
