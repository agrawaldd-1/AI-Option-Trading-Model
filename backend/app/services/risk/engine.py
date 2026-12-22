import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.risk import (
    RiskCapitalSnapshot,
    RiskExposureSnapshot,
    RiskLifecycleEvent,
    RiskTradeEvaluation,
    RiskTradeProposal,
)
from app.services.risk.capital_manager import ensure_risk_config_and_account, record_capital_snapshot
from app.services.risk.configuration import RiskConfig, load_risk_config
from app.services.risk.contract_risk import validate_contract_risk
from app.services.risk.cooldown import check_cooldown_status
from app.services.risk.daily_limits import check_daily_and_weekly_limits
from app.services.risk.drawdown import check_drawdown_limit
from app.services.risk.exposure import check_portfolio_exposure
from app.services.risk.kill_switch import check_kill_switch
from app.services.risk.position_sizing import compute_position_sizing
from app.services.risk.pre_trade_filters import validate_pre_trade_inputs
from app.services.risk.risk_reward import evaluate_net_risk_reward
from app.services.risk.schemas import RiskEvaluationRequest
from app.services.risk.session_control import check_session_and_expiry
from app.services.risk.stop_loss import compute_stop_loss
from app.services.risk.targets import compute_targets
from app.services.risk.trade_proposal import build_trade_proposal_payload


def evaluate_risk_decision(
    db: Session,
    req: RiskEvaluationRequest,
    *,
    persist: bool = True,
    cfg_override: RiskConfig | None = None,
    cfg_hash_override: str | None = None,
) -> dict[str, Any]:
    """
    Deterministic, fail-closed Phase 12 Risk Management & Capital Protection Engine.
    Never executes live or paper orders (execution_authorized=False).
    """
    cfg, cfg_hash = (cfg_override, cfg_hash_override or "override") if cfg_override else load_risk_config()
    acct = ensure_risk_config_and_account(db, cfg, cfg_hash, account_uid=req.account_uid)

    ml_uid = str(req.ml_decision.get("model_uid") or cfg.frozen_ml_pin.model_uid)
    ml_pol = str(req.ml_decision.get("policy_version") or cfg.frozen_ml_pin.policy_version)

    if persist:
        dup = db.execute(
            select(RiskTradeEvaluation).where(
                RiskTradeEvaluation.mode == req.mode,
                RiskTradeEvaluation.config_version == cfg.version,
                RiskTradeEvaluation.decision_timestamp == req.decision_timestamp,
                RiskTradeEvaluation.source_episode_key == req.source_episode_key,
                RiskTradeEvaluation.ml_policy_version == ml_pol,
            )
        ).scalar_one_or_none()
        if dup is not None:
            return {
                "evaluation_uid": dup.evaluation_uid,
                "duplicate_episode_reused": True,
                "risk_decision": dup.risk_decision,
                "rejection_reasons": dup.rejection_reasons_json,
                "permissible_lots": dup.permissible_lots,
                "net_risk_reward": dup.net_risk_reward,
                "details": dup.details_json,
                "research_only": True,
                "execution_authorized": False,
                "production_approved": False,
                "live_trading_enabled": False,
            }

    rejection_reasons: list[str] = []
    details: dict[str, Any] = {"config_version": cfg.version, "mode": req.mode}

    # 1. Kill Switch (highest priority)
    ks_ok, ks_reasons, ks_state = check_kill_switch(db, req.account_uid)
    details["kill_switch_state"] = ks_state
    if not ks_ok:
        rejection_reasons.extend(ks_reasons)

    # 2. Account limits: Daily/Weekly loss, Max Drawdown, Cooldown
    dl_ok, dl_reasons = check_daily_and_weekly_limits(acct, cfg)
    dd_ok, dd_reasons = check_drawdown_limit(acct, cfg)
    cd_ok, cd_reasons = check_cooldown_status(acct, cfg, req.as_of_timestamp)
    for ok_f, rs in ((dl_ok, dl_reasons), (dd_ok, dd_reasons), (cd_ok, cd_reasons)):
        if not ok_f:
            rejection_reasons.extend(rs)

    # 3. Session & Expiry safeguards
    sess_ok, sess_reasons = check_session_and_expiry(
        decision_timestamp=req.decision_timestamp,
        available_at=req.available_at,
        as_of_timestamp=req.as_of_timestamp,
        expiry_date=req.contract.expiry_date if req.contract else None,
        cfg=cfg,
    )
    if not sess_ok:
        rejection_reasons.extend(sess_reasons)

    # 4. Pre-trade Strategy & Frozen ML safeguards
    pre_ok, pre_reasons = validate_pre_trade_inputs(req, cfg)
    if not pre_ok:
        rejection_reasons.extend(pre_reasons)

    # 5. Option Contract Risk & Liquidity
    c_ok, c_reasons, c_meta = validate_contract_risk(req.contract, req.strategy_direction, cfg)
    details["contract_validation"] = c_meta
    if not c_ok:
        rejection_reasons.extend(c_reasons)

    # 6. Stop-Loss, Targets, Position Sizing, Net R:R, Portfolio Exposure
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
                        proposed_premium_inr=float(sz_meta["max_premium_at_risk_inr"]),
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

    # Deduplicate rejection reasons deterministically
    unique_reasons = list(dict.fromkeys(rejection_reasons))
    risk_decision = "RISK_APPROVED" if len(unique_reasons) == 0 and proposal_payload is not None else "RISK_REJECTED"
    eval_uid = f"reval_{uuid.uuid4().hex[:16]}"

    if persist:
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
            .on_conflict_do_nothing(constraint="uq_risk_eval_episode")
        )
        db.execute(stmt)
        ev_row = db.execute(
            select(RiskTradeEvaluation).where(
                RiskTradeEvaluation.mode == req.mode,
                RiskTradeEvaluation.config_version == cfg.version,
                RiskTradeEvaluation.decision_timestamp == req.decision_timestamp,
                RiskTradeEvaluation.source_episode_key == req.source_episode_key,
                RiskTradeEvaluation.ml_policy_version == ml_pol,
            )
        ).scalar_one()
        db.add(
            RiskLifecycleEvent(
                evaluation_id=ev_row.id,
                event_type=risk_decision,
                payload_json={"reasons": unique_reasons, "permissible_lots": permissible_lots},
            )
        )
        if proposal_payload is not None:
            p_stmt = (
                pg_insert(RiskTradeProposal)
                .values(
                    proposal_uid=proposal_payload["proposal_uid"],
                    evaluation_id=ev_row.id,
                    mode=req.mode,
                    config_version=cfg.version,
                    decision_timestamp=req.decision_timestamp,
                    source_episode_key=req.source_episode_key,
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
                .on_conflict_do_nothing(constraint="uq_risk_prop_episode")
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
        "proposal": proposal_payload,
        "details": details,
        "research_only": True,
        "execution_authorized": False,
        "production_approved": False,
        "live_trading_enabled": False,
    }
