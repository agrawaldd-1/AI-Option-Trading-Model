import uuid
from typing import Any

from app.services.risk.schemas import RiskEvaluationRequest


def build_trade_proposal_payload(
    *,
    req: RiskEvaluationRequest,
    config_version: str,
    entry_price: float,
    stop_loss_price: float,
    target_price: float,
    sizing: dict[str, Any],
    rr_metrics: dict[str, Any],
) -> dict[str, Any]:
    assert req.contract is not None
    return {
        "proposal_uid": f"prop_{uuid.uuid4().hex[:16]}",
        "mode": req.mode,
        "config_version": config_version,
        "decision_timestamp": req.decision_timestamp.isoformat(),
        "source_episode_key": req.source_episode_key,
        "ml_policy_version": str(req.ml_decision.get("policy_version", "")),
        "contract_symbol": req.contract.contract_symbol,
        "option_type": req.contract.option_type,
        "strike_price": float(req.contract.strike_price),
        "expiry_date": req.contract.expiry_date.isoformat(),
        "lot_size": int(req.contract.lot_size or 0),
        "lots": int(sizing["permissible_lots"]),
        "quantity": int(sizing["quantity"]),
        "entry_price": round(entry_price, 2),
        "stop_loss_price": round(stop_loss_price, 2),
        "target_price": round(target_price, 2),
        "estimated_charges_inr": float(sizing["estimated_charges"]["total_estimated_charges_inr"]),
        "estimated_slippage_inr": float(sizing["estimated_slippage"]["total_estimated_slippage_inr"]),
        "required_capital_inr": float(sizing["required_capital_inr"]),
        "net_risk_inr": float(rr_metrics["estimated_net_risk_inr"]),
        "net_reward_inr": float(rr_metrics["estimated_net_reward_inr"]),
        "net_risk_reward": float(rr_metrics["net_risk_reward"]),
        "max_premium_at_risk_inr": float(sizing["max_premium_at_risk_inr"]),
        "status": "PROPOSED_RESEARCH_ONLY",
        "research_only": True,
        "execution_authorized": False,
        "live_trading_enabled": False,
    }
