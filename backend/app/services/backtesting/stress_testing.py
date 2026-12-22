from typing import Any


def run_synthetic_stress_scenarios(
    *,
    base_net_pnl_inr: float | None,
    base_charges_inr: float,
    base_slippage_inr: float,
) -> list[dict[str, Any]]:
    """
    Deterministic hypothetical stress scenarios (clearly marked synthetic/hypothetical).
    """
    if base_net_pnl_inr is None:
        return [
            {
                "scenario_name": "MISSING_EXECUTION_DATA",
                "hypothetical": True,
                "status": "NOT_APPLICABLE_INSUFFICIENT_DATA",
                "stressed_net_pnl_inr": None,
            }
        ]
    return [
        {
            "scenario_name": "HIGHER_SLIPPAGE_2X",
            "hypothetical": True,
            "stressed_net_pnl_inr": round(base_net_pnl_inr - base_slippage_inr, 2),
        },
        {
            "scenario_name": "WIDER_SPREAD_2X",
            "hypothetical": True,
            "stressed_net_pnl_inr": round(base_net_pnl_inr - (base_slippage_inr * 1.5), 2),
        },
        {
            "scenario_name": "DELAYED_FILL_AND_GAP",
            "hypothetical": True,
            "stressed_net_pnl_inr": round(base_net_pnl_inr - (base_slippage_inr * 2.0) - (base_charges_inr * 0.1), 2),
        },
    ]
