from typing import Any

from app.services.backtesting.strategy_analysis import compute_subgroup_breakdown


def compute_all_breakdowns(trades: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "by_strategy": compute_subgroup_breakdown(trades, "strategy_name"),
        "by_volatility_regime": compute_subgroup_breakdown(trades, "volatility_regime"),
        "by_exit_reason": compute_subgroup_breakdown(trades, "exit_reason"),
    }
