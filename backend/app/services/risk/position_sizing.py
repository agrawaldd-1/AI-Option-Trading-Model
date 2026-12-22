import math
from typing import Any

from app.models.risk import RiskCapitalAccount
from app.services.risk.capital_manager import compute_account_risk_budget
from app.services.risk.configuration import RiskConfig
from app.services.risk.slippage import estimate_adverse_slippage
from app.services.risk.transaction_costs import estimate_round_trip_transaction_costs


def compute_position_sizing(
    *,
    acct: RiskCapitalAccount,
    entry_price: float,
    stop_loss_price: float,
    target_price: float,
    lot_size: int,
    cfg: RiskConfig,
    include_gap_buffer: bool = False,
) -> tuple[bool, list[str], dict[str, Any]]:
    if lot_size <= 0 or entry_price <= 0 or stop_loss_price <= 0 or stop_loss_price >= entry_price:
        return False, ["INVALID_POSITION_SIZING_INPUTS"], {"permissible_lots": 0, "quantity": 0}

    budget = compute_account_risk_budget(acct, cfg)
    risk_budget_inr = budget["effective_risk_budget_inr"]
    cap_budget_inr = min(budget["available_cash"], budget["remaining_premium_exposure_inr"])

    stop_distance = entry_price - stop_loss_price
    slip_1_unit = estimate_adverse_slippage(
        entry_price=entry_price,
        stop_loss_price=stop_loss_price,
        quantity=1,
        cfg=cfg,
        include_gap_buffer=include_gap_buffer,
    )["total_slippage_per_unit"]

    per_unit_risk = stop_distance + slip_1_unit
    risk_per_lot_est = per_unit_risk * lot_size
    if risk_per_lot_est <= 0 or risk_budget_inr <= 0 or cap_budget_inr <= 0:
        return False, ["ZERO_PERMISSIBLE_LOTS"], {"permissible_lots": 0, "quantity": 0}

    max_lots_by_risk = int(math.floor(risk_budget_inr / risk_per_lot_est))
    max_lots_by_cap = int(math.floor(cap_budget_inr / (entry_price * lot_size)))
    lots = min(max_lots_by_risk, max_lots_by_cap)

    # Iteratively refine to include estimated round-trip charges inside risk & capital budgets
    charges_dict: dict[str, Any] = {}
    slip_dict: dict[str, Any] = {}
    while lots > 0:
        qty = lots * lot_size
        charges_dict = estimate_round_trip_transaction_costs(
            entry_price=entry_price,
            exit_price=target_price,
            quantity=qty,
            cfg=cfg,
        )
        slip_dict = estimate_adverse_slippage(
            entry_price=entry_price,
            stop_loss_price=stop_loss_price,
            quantity=qty,
            cfg=cfg,
            include_gap_buffer=include_gap_buffer,
        )
        total_charges = charges_dict["total_estimated_charges_inr"]
        total_slip = slip_dict["total_estimated_slippage_inr"]
        total_risk = (stop_distance * qty) + total_charges + total_slip
        req_capital = (entry_price * qty) + total_charges
        if total_risk <= risk_budget_inr and req_capital <= cap_budget_inr:
            break
        lots -= 1

    if lots <= 0:
        return (
            False,
            ["ZERO_PERMISSIBLE_LOTS"],
            {
                "risk_budget_available_inr": risk_budget_inr,
                "estimated_premium_entry": round(entry_price, 2),
                "estimated_premium_stop_loss": round(stop_loss_price, 2),
                "stop_distance": round(stop_distance, 2),
                "risk_per_unit": round(per_unit_risk, 4),
                "risk_per_lot": round(risk_per_lot_est, 2),
                "permissible_lots": 0,
                "quantity": 0,
            },
        )

    qty = lots * lot_size
    req_capital = round((entry_price * qty) + charges_dict["total_estimated_charges_inr"], 2)
    max_premium_at_risk = round(entry_price * qty, 2)
    return (
        True,
        [],
        {
            "risk_budget_available_inr": risk_budget_inr,
            "estimated_premium_entry": round(entry_price, 2),
            "estimated_premium_stop_loss": round(stop_loss_price, 2),
            "stop_distance": round(stop_distance, 2),
            "risk_per_unit": round(per_unit_risk, 4),
            "risk_per_lot": round(risk_per_lot_est, 2),
            "estimated_charges": charges_dict,
            "estimated_slippage": slip_dict,
            "required_capital_inr": req_capital,
            "max_premium_at_risk_inr": max_premium_at_risk,
            "permissible_lots": lots,
            "quantity": qty,
        },
    )
