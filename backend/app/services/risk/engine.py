import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.ml import MLResearchDecisionLog
from app.models.risk import (
    RiskCapitalAccount,
    RiskExposureSnapshot,
    RiskLifecycleEvent,
    RiskTradeEvaluation,
    RiskTradeProposal,
)
from app.models.strategies import StrategyDecisionLedger
from app.services.risk.capital_manager import ensure_risk_config_and_account, record_capital_snapshot
from app.services.risk.configuration import RiskConfig, load_risk_config
from app.services.risk.contract_risk import validate_contract_risk
from app.services.risk.cooldown import check_cooldown_status
from app.services.risk.daily_limits import check_daily_and_weekly_limits
from app.services.risk.drawdown import check_drawdown_limit
from app.services.risk.exposure import check_portfolio_exposure
from app.services.risk.kill_switch import check_kill_switch, trigger_kill_switch_halt
from app.services.risk.position_sizing import compute_position_sizing
from app.services.risk.pre_trade_filters import validate_pre_trade_inputs
from app.services.risk.risk_reward import evaluate_net_risk_reward
from app.services.risk.schemas import RiskEvaluationRequest
from app.services.risk.session_control import check_session_and_expiry
from app.services.risk.stop_loss import compute_stop_loss
from app.services.risk.targets import compute_targets
from app.services.risk.trade_proposal import build_trade_proposal_payload


def _resolve_authoritative_provenance(db: Session, req: RiskEvaluationRequest, cfg: RiskConfig) -> tuple[RiskEvaluationRequest, list[str]]:
    """
    For AUTHORITATIVE_RESEARCH, override any client-supplied ML, strategy, spot, and option
    fields with persisted authoritative DB records (MLResearchDecisionLog, StrategyDecisionLedger,
    MarketCandle). Rejects caller-fabricated values and enforces inference_timestamp <= as_of_timestamp.
    """
    from app.models.instrument import Instrument
    from app.models.market_candle import MarketCandle
    from app.services.risk.schemas import SpotContextInput

    pin = cfg.frozen_ml_pin
    reasons: list[str] = []
    as_of = req.as_of_timestamp if req.as_of_timestamp.tzinfo else req.as_of_timestamp.replace(tzinfo=timezone.utc)

    ml_log = db.execute(
        select(MLResearchDecisionLog)
        .where(
            MLResearchDecisionLog.model_uid == pin.model_uid,
            MLResearchDecisionLog.policy_version == pin.policy_version,
            MLResearchDecisionLog.horizon_minutes == pin.horizon_minutes,
            MLResearchDecisionLog.decision_timestamp == req.decision_timestamp,
            MLResearchDecisionLog.inference_timestamp <= as_of,
        )
        .order_by(MLResearchDecisionLog.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    led = db.execute(
        select(StrategyDecisionLedger)
        .where(
            StrategyDecisionLedger.underlying == "NIFTY",
            StrategyDecisionLedger.timeframe == "5m",
            StrategyDecisionLedger.research_profile == "SPOT_RESEARCH_BASELINE",
            StrategyDecisionLedger.strategy_version == "1.0.3",
            StrategyDecisionLedger.dataset_version == "pg_strat_41fa91b6913b",
            StrategyDecisionLedger.decision_timestamp == req.decision_timestamp,
            StrategyDecisionLedger.available_at <= as_of,
        )
        .limit(1)
    ).scalar_one_or_none()

    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    spot_candle = (
        db.execute(
            select(MarketCandle)
            .where(
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
                MarketCandle.timestamp == req.decision_timestamp,
            )
            .limit(1)
        ).scalar_one_or_none()
        if inst is not None
        else None
    )

    if ml_log is None:
        reasons.append("MISSING_AUTHORITATIVE_ML_LOG")
    if led is None:
        reasons.append("MISSING_AUTHORITATIVE_STRATEGY_LEDGER")
    if spot_candle is None:
        reasons.append("MISSING_AUTHORITATIVE_SPOT_CANDLE")
    # Offline DB has no verified server-side intraday option quotes; reject caller-fabricated contract quotes
    if req.contract is not None:
        reasons.append("UNVERIFIED_CALLER_OPTION_CONTRACT")
    else:
        reasons.append("MISSING_SERVER_OPTION_QUOTE")
    if reasons:
        return req.model_copy(update={"contract": None}), reasons

    assert ml_log is not None and led is not None and spot_candle is not None
    led_avail = led.available_at if led.available_at.tzinfo else led.available_at.replace(tzinfo=timezone.utc)
    ml_avail = ml_log.available_at if (ml_log.available_at and ml_log.available_at.tzinfo) else (
        ml_log.available_at.replace(tzinfo=timezone.utc) if ml_log.available_at else req.available_at
    )
    auth_ml = {
        "model_uid": ml_log.model_uid,
        "policy_version": ml_log.policy_version,
        "horizon_minutes": ml_log.horizon_minutes,
        "decision": ml_log.decision,
        "raw_movement_score": ml_log.raw_movement_score,
        "threshold_value": ml_log.threshold_value,
        "authoritative": True,
        "diagnostic_only": False,
        "execution_authorized": False,
        "rejection_reasons": ml_log.rejection_reasons_json,
    }
    updated = req.model_copy(
        update={
            "strategy_name": str(led.strategy_name),
            "strategy_direction": str(led.decision),
            "source_episode_key": str(led.source_episode_key or f"{led.strategy_name}_{req.decision_timestamp.isoformat()}"),
            "available_at": max(led_avail, ml_avail),
            "ml_decision": auth_ml,
            "spot_context": SpotContextInput(spot_price=float(spot_candle.close), data_quality_status="VALID"),
            "contract": None,
        }
    )
    return updated, []


def evaluate_risk_decision(
    db: Session,
    req: RiskEvaluationRequest,
    *,
    persist: bool = True,
    cfg_override: RiskConfig | None = None,
    cfg_hash_override: str | None = None,
    account_override: RiskCapitalAccount | None = None,
) -> dict[str, Any]:
    """
    Deterministic, fail-closed Phase 12.1 Risk Management & Capital Protection Engine.
    - Enforces state isolation across SYNTHETIC_DIAGNOSTIC, HISTORICAL_REPLAY, and AUTHORITATIVE_RESEARCH.
    - Checks live kill-switch state before any duplicate-episode reuse.
    - Never executes live or paper orders (execution_authorized=False).
    """
    cfg, cfg_hash = (cfg_override, cfg_hash_override or "override") if cfg_override else load_risk_config()
    is_replay = req.mode == "HISTORICAL_REPLAY"
    is_diagnostic = req.mode == "SYNTHETIC_DIAGNOSTIC"

    if account_override is not None:
        acct = account_override
    elif is_replay:
        # Historical replay must not depend on current operational account P&L or kill switch.
        init_cap = float(cfg.capital.initial_simulated_capital)
        acct = RiskCapitalAccount(
            account_uid=req.account_uid,
            config_version=cfg.version,
            initial_capital=init_cap,
            available_cash=init_cap,
            reserved_capital=0.0,
            used_capital=0.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            total_equity=init_cap,
            max_equity=init_cap,
            current_drawdown_pct=0.0,
            open_positions_count=0,
            daily_trades_count=0,
            daily_realized_pnl=0.0,
            weekly_realized_pnl=0.0,
            consecutive_losses=0,
            research_only=True,
            execution_authorized=False,
        )
    else:
        acct = ensure_risk_config_and_account(db, cfg, cfg_hash, account_uid=req.account_uid)

    rejection_reasons: list[str] = []
    details: dict[str, Any] = {"config_version": cfg.version, "mode": req.mode}

    # 1. Kill Switch ALWAYS checked first (even before duplicate-episode reuse)
    if not is_replay:
        ks_ok, ks_reasons, ks_state = check_kill_switch(db, req.account_uid)
        details["kill_switch_state"] = ks_state
        if not ks_ok:
            rejection_reasons.extend(ks_reasons)
    else:
        details["kill_switch_state"] = "ISOLATED_HISTORICAL_REPLAY"

    # 2. Authoritative provenance override for AUTHORITATIVE_RESEARCH
    if req.mode == "AUTHORITATIVE_RESEARCH":
        req, auth_err = _resolve_authoritative_provenance(db, req, cfg)
        if auth_err:
            rejection_reasons.extend(auth_err)

    ml_uid = str(req.ml_decision.get("model_uid") or cfg.frozen_ml_pin.model_uid)
    ml_pol = str(req.ml_decision.get("policy_version") or cfg.frozen_ml_pin.policy_version)

    # Duplicate reuse ONLY allowed if kill switch is not halted!
    if persist and not rejection_reasons:
        dup = db.execute(
            select(RiskTradeEvaluation).where(
                RiskTradeEvaluation.mode == req.mode,
                RiskTradeEvaluation.config_version == cfg.version,
                RiskTradeEvaluation.account_uid == req.account_uid,
                RiskTradeEvaluation.decision_timestamp == req.decision_timestamp,
                RiskTradeEvaluation.source_episode_key == req.source_episode_key,
                RiskTradeEvaluation.ml_model_uid == ml_uid,
                RiskTradeEvaluation.ml_policy_version == ml_pol,
            )
        ).scalar_one_or_none()
        if dup is not None:
            return {
                "evaluation_uid": dup.evaluation_uid,
                "duplicate_episode_reused": True,
                "reused_audit_only": True,
                "risk_decision": dup.risk_decision,
                "rejection_reasons": dup.rejection_reasons_json,
                "permissible_lots": dup.permissible_lots,
                "net_risk_reward": dup.net_risk_reward,
                "proposal": None,
                "details": dup.details_json,
                "research_only": True,
                "execution_authorized": False,
                "production_approved": False,
                "live_trading_enabled": False,
            }

    # 3. Account limits: Daily/Weekly loss, Max Drawdown, Cooldown + automatic halt on operational accounts
    dl_ok, dl_reasons = check_daily_and_weekly_limits(acct, cfg)
    dd_ok, dd_reasons = check_drawdown_limit(acct, cfg)
    cd_ok, cd_reasons = check_cooldown_status(acct, cfg, req.as_of_timestamp)
    for ok_f, rs in ((dl_ok, dl_reasons), (dd_ok, dd_reasons), (cd_ok, cd_reasons)):
        if not ok_f:
            rejection_reasons.extend(rs)

    if req.mode == "AUTHORITATIVE_RESEARCH":
        if "DAILY_LOSS_LIMIT_BREACHED" in dl_reasons and cfg.kill_switch.auto_halt_on_daily_loss:
            trigger_kill_switch_halt(
                db,
                account_uid=req.account_uid,
                new_state="DAILY_LOSS_HALT",
                reason="Automatic halt: daily loss limit breached",
                authorized_by="SYSTEM_AUTO_HALT",
            )
            rejection_reasons.append("KILL_SWITCH_DAILY_LOSS_HALT")
        if "MAX_PORTFOLIO_DRAWDOWN_BREACHED" in dd_reasons and cfg.kill_switch.auto_halt_on_drawdown:
            trigger_kill_switch_halt(
                db,
                account_uid=req.account_uid,
                new_state="DRAWDOWN_HALT",
                reason="Automatic halt: max portfolio drawdown breached",
                authorized_by="SYSTEM_AUTO_HALT",
            )
            rejection_reasons.append("KILL_SWITCH_DRAWDOWN_HALT")

    # 4. Session, Calendar & Expiry safeguards
    sess_ok, sess_reasons = check_session_and_expiry(
        decision_timestamp=req.decision_timestamp,
        available_at=req.available_at,
        as_of_timestamp=req.as_of_timestamp,
        expiry_date=req.contract.expiry_date if req.contract else None,
        cfg=cfg,
    )
    if not sess_ok:
        rejection_reasons.extend(sess_reasons)

    # 5. Pre-trade Strategy & Frozen ML safeguards
    pre_ok, pre_reasons = validate_pre_trade_inputs(req, cfg)
    if not pre_ok:
        rejection_reasons.extend(pre_reasons)

    # 6. Option Contract Risk & Liquidity (with quote timestamp freshness)
    c_ok, c_reasons, c_meta = validate_contract_risk(
        req.contract, req.strategy_direction, cfg, as_of_timestamp=req.as_of_timestamp
    )
    details["contract_validation"] = c_meta
    if not c_ok:
        rejection_reasons.extend(c_reasons)

    # 7. Stop-Loss, Targets, Position Sizing, Net R:R, Portfolio Exposure
    proposal_payload: dict[str, Any] | None = None
    permissible_lots = 0
    net_rr_val: float | None = None

    if c_ok and req.contract is not None and req.spot_context is not None and req.strategy_direction in ("BUY_CE", "BUY_PE"):
        entry_px = float(c_meta["entry_price_estimate"])
        sl_ok, sl_reasons, sl_meta = compute_stop_loss(
            entry_price=entry_px,
            strategy_direction=req.strategy_direction,
            spot_ctx=req.spot_context,
            cfg=cfg,
            method=req.stop_loss_method,
        )
        details["stop_loss"] = sl_meta
        if not sl_ok:
            rejection_reasons.extend(sl_reasons)
        else:
            sl_px = float(sl_meta["option_premium_stop_loss"])
            tg_ok, tg_reasons, tg_meta = compute_targets(
                entry_price=entry_px,
                stop_loss_price=sl_px,
                strategy_direction=req.strategy_direction,
                spot_ctx=req.spot_context,
                cfg=cfg,
                method=req.target_method,
            )
            details["targets"] = tg_meta
            if not tg_ok:
                rejection_reasons.extend(tg_reasons)
            else:
                tg_px = float(tg_meta["primary_target_price"])
                lot_sz = int(req.contract.lot_size or 0)
                sz_ok, sz_reasons, sz_meta = compute_position_sizing(
                    acct=acct,
                    entry_price=entry_px,
                    stop_loss_price=sl_px,
                    target_price=tg_px,
                    lot_size=lot_sz,
                    cfg=cfg,
                )
                details["position_sizing"] = sz_meta
                if not sz_ok:
                    rejection_reasons.extend(sz_reasons)
                else:
                    permissible_lots = int(sz_meta["permissible_lots"])
                    qty = int(sz_meta["quantity"])
                    rr_ok, rr_reasons, rr_meta = evaluate_net_risk_reward(
                        entry_price=entry_px,
                        stop_loss_price=sl_px,
                        target_price=tg_px,
                        quantity=qty,
                        estimated_charges_inr=float(sz_meta["estimated_charges"]["total_estimated_charges_inr"]),
                        estimated_slippage_inr=float(sz_meta["estimated_slippage"]["total_estimated_slippage_inr"]),
                        cfg=cfg,
                    )
                    details["risk_reward"] = rr_meta
                    net_rr_val = rr_meta.get("net_risk_reward")
                    if not rr_ok:
                        rejection_reasons.extend(rr_reasons)

                    exp_ok, exp_reasons, exp_meta = check_portfolio_exposure(
                        acct,
                        cfg,
                        proposed_capital_inr=float(sz_meta["required_capital_inr"]),
                        proposed_premium_inr=float(sz_meta["full_premium_stress_exposure_inr"]),
                    )
                    details["exposure"] = exp_meta
                    if not exp_ok:
                        rejection_reasons.extend(exp_reasons)

                    if not rejection_reasons:
                        proposal_payload = build_trade_proposal_payload(
                            req=req,
                            config_version=cfg.version,
                            entry_price=entry_px,
                            stop_loss_price=sl_px,
                            target_price=tg_px,
                            sizing=sz_meta,
                            rr_metrics=rr_meta,
                        )
                        if is_diagnostic:
                            proposal_payload["status"] = "DIAGNOSTIC_NON_ACTIONABLE"
                            proposal_payload["actionable"] = False

    unique_reasons = list(dict.fromkeys(rejection_reasons))
    risk_decision = "RISK_APPROVED" if len(unique_reasons) == 0 and proposal_payload is not None else "RISK_REJECTED"
    eval_uid = f"reval_{uuid.uuid4().hex[:16]}"

    if persist and not is_diagnostic:
        stmt = (
            pg_insert(RiskTradeEvaluation)
            .values(
                evaluation_uid=eval_uid,
                mode=req.mode,
                config_version=cfg.version,
                account_uid=req.account_uid,
                decision_timestamp=req.decision_timestamp,
                available_at=req.available_at,
                as_of_timestamp=req.as_of_timestamp,
                strategy_name=req.strategy_name,
                strategy_direction=req.strategy_direction,
                source_episode_key=req.source_episode_key,
                ml_model_uid=ml_uid,
                ml_policy_version=ml_pol,
                raw_movement_score=req.ml_decision.get("raw_movement_score"),
                ml_threshold=req.ml_decision.get("threshold_value"),
                contract_symbol=req.contract.contract_symbol if req.contract else None,
                lot_size=req.contract.lot_size if req.contract else None,
                permissible_lots=permissible_lots,
                net_risk_reward=net_rr_val,
                risk_decision=risk_decision,
                rejection_reasons_json=unique_reasons,
                details_json=details,
                execution_authorized=False,
                created_at=datetime.now(timezone.utc),
            )
            .on_conflict_do_nothing(constraint="uq_risk_eval_episode_v2")
            .returning(RiskTradeEvaluation.id)
        )
        inserted_id = db.execute(stmt).scalar_one_or_none()
        ev_row = db.execute(
            select(RiskTradeEvaluation).where(
                RiskTradeEvaluation.mode == req.mode,
                RiskTradeEvaluation.config_version == cfg.version,
                RiskTradeEvaluation.account_uid == req.account_uid,
                RiskTradeEvaluation.decision_timestamp == req.decision_timestamp,
                RiskTradeEvaluation.source_episode_key == req.source_episode_key,
                RiskTradeEvaluation.ml_model_uid == ml_uid,
                RiskTradeEvaluation.ml_policy_version == ml_pol,
            )
        ).scalar_one()
        if inserted_id is not None:
            db.add(
                RiskLifecycleEvent(
                    evaluation_id=ev_row.id,
                    event_type=risk_decision,
                    payload_json={"reasons": unique_reasons, "permissible_lots": permissible_lots},
                )
            )
            if proposal_payload is not None and req.mode == "AUTHORITATIVE_RESEARCH":
                p_stmt = (
                    pg_insert(RiskTradeProposal)
                    .values(
                        proposal_uid=proposal_payload["proposal_uid"],
                        evaluation_id=ev_row.id,
                        mode=req.mode,
                        config_version=cfg.version,
                        account_uid=req.account_uid,
                        decision_timestamp=req.decision_timestamp,
                        source_episode_key=req.source_episode_key,
                        ml_model_uid=ml_uid,
                        ml_policy_version=ml_pol,
                        contract_symbol=proposal_payload["contract_symbol"],
                        option_type=proposal_payload["option_type"],
                        strike_price=proposal_payload["strike_price"],
                        expiry_date=req.contract.expiry_date,  # type: ignore[union-attr]
                        lot_size=proposal_payload["lot_size"],
                        lots=proposal_payload["lots"],
                        quantity=proposal_payload["quantity"],
                        entry_price=proposal_payload["entry_price"],
                        stop_loss_price=proposal_payload["stop_loss_price"],
                        target_price=proposal_payload["target_price"],
                        estimated_charges_inr=proposal_payload["estimated_charges_inr"],
                        estimated_slippage_inr=proposal_payload["estimated_slippage_inr"],
                        required_capital_inr=proposal_payload["required_capital_inr"],
                        net_risk_inr=proposal_payload["net_risk_inr"],
                        net_reward_inr=proposal_payload["net_reward_inr"],
                        net_risk_reward=proposal_payload["net_risk_reward"],
                        max_premium_at_risk_inr=proposal_payload["max_premium_at_risk_inr"],
                        status="PROPOSED_RESEARCH_ONLY",
                        execution_authorized=False,
                        created_at=datetime.now(timezone.utc),
                    )
                    .on_conflict_do_nothing(constraint="uq_risk_prop_episode_v2")
                )
                db.execute(p_stmt)
                record_capital_snapshot(db, acct, req.as_of_timestamp)
                db.add(
                    RiskExposureSnapshot(
                        account_uid=req.account_uid,
                        as_of_timestamp=req.as_of_timestamp,
                        total_capital_exposure_inr=float(acct.used_capital),
                        total_premium_exposure_inr=float(acct.used_capital),
                        exposure_pct=round(float(acct.used_capital) / max(float(acct.total_equity), 1e-9), 4),
                        open_positions_count=int(acct.open_positions_count),
                        details_json={"proposal_uid": proposal_payload["proposal_uid"]},
                    )
                )
        db.commit()
        eval_uid = ev_row.evaluation_uid

    return {
        "evaluation_uid": eval_uid,
        "duplicate_episode_reused": False,
        "risk_decision": risk_decision,
        "rejection_reasons": unique_reasons,
        "permissible_lots": permissible_lots,
        "net_risk_reward": net_rr_val,
        "proposal": None if is_diagnostic else proposal_payload,
        "diagnostic_proposal": proposal_payload if is_diagnostic else None,
        "actionable": bool((not is_diagnostic) and proposal_payload is not None),
        "details": details,
        "research_only": True,
        "execution_authorized": False,
        "production_approved": False,
        "live_trading_enabled": False,
    }
