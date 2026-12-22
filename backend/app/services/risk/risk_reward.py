from typing import Any

from app.services.risk.configuration import RiskConfig


def evaluate_net_risk_reward(
    *,
    entry_price: float,
    stop_loss_price: float,
    target_price: float,
    quantity: int,
    estimated_charges_inr: float,
    estimated_slippage_inr: float,
    cfg: RiskConfig,
) -> tuple[bool, list[str], dict[str, Any]]:
    if quantity <= 0:
        return False, ["ZERO_QUANTITY_FOR_RISK_REWARD"], {}
    if stop_loss_price >= entry_price or target_price <= entry_price:
        return False, ["INVALID_STOP_OR_TARGET_GEOMETRY"], {}

    total_costs = float(estimated_charges_inr) + float(estimated_slippage_inr)
    gross_reward = (target_price - entry_price) * quantity
    stop_loss_loss = (entry_price - stop_loss_price) * quantity

    net_reward = gross_reward - total_costs
    net_risk = stop_loss_loss + total_costs

    reasons: list[str] = []
    if net_risk <= 0:
        reasons.append("NON_POSITIVE_NET_RISK")
    if net_reward <= 0:
        reasons.append("NON_POSITIVE_NET_REWARD")

    net_rr = (net_reward / net_risk) if net_risk > 0 else 0.0
    if net_rr < cfg.risk_reward.min_net_risk_reward:
        reasons.append("NET_RISK_REWARD_BELOW_MINIMUM")

    return (
        len(reasons) == 0,
        reasons,
        {
            "gross_reward_inr": round(gross_reward, 2),
            "stop_loss_loss_inr": round(stop_loss_loss, 2),
            "estimated_total_costs_inr": round(total_costs, 2),
            "estimated_net_reward_inr": round(net_reward, 2),
            "estimated_net_risk_inr": round(net_risk, 2),
            "net_risk_reward": round(net_rr, 4),
            "min_required_net_risk_reward": cfg.risk_reward.min_net_risk_reward,
        },
    )
