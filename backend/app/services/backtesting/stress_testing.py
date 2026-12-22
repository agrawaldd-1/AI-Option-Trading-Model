from typing import Any


def run_synthetic_stress_scenarios(
    *,
    base_net_pnl_inr: float | None,
    base_charges_inr: float,
    base_slippage_inr: float,
) -> list[dict[str, Any]]:
    """
    Clearly label arithmetic cost sensitivity separately from simulated execution stress tests.
    Never represents arithmetic P&L deductions as simulated delayed fills or wider spreads.
    """
    if base_net_pnl_inr is None:
        return [
            {
                "scenario_name": "MISSING_EXECUTION_DATA",
                "category": "ARITHMETIC_COST_SENSITIVITY_ONLY",
                "is_simulated_execution": False,
                "status": "NOT_APPLICABLE_INSUFFICIENT_DATA",
                "stressed_net_pnl_inr": None,
            }
        ]
    return [
        {
            "scenario_name": "ARITHMETIC_SLIPPAGE_2X_SENSITIVITY",
            "category": "ARITHMETIC_COST_SENSITIVITY_ONLY",
            "is_simulated_execution": False,
            "stressed_net_pnl_inr": round(base_net_pnl_inr - base_slippage_inr, 2),
        },
        {
            "scenario_name": "ARITHMETIC_CHARGES_1_5X_SENSITIVITY",
            "category": "ARITHMETIC_COST_SENSITIVITY_ONLY",
            "is_simulated_execution": False,
            "stressed_net_pnl_inr": round(base_net_pnl_inr - (base_charges_inr * 0.5), 2),
        },
    ]
