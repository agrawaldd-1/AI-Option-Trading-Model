from typing import Any


def build_benchmark_comparisons(
    *,
    strategy_only_signals: int,
    ml_passed_signals: int,
    risk_approved_signals: int,
    net_pnl_inr: float | None,
) -> list[dict[str, Any]]:
    return [
        {
            "comparator_name": "STRATEGY_ONLY_COMPARATOR",
            "signals_count": strategy_only_signals,
            "net_pnl_inr": None,
            "note": "Research comparator only; no automatic strategy-only operational fallback.",
        },
        {
            "comparator_name": "STRATEGY_PLUS_FROZEN_ML",
            "signals_count": ml_passed_signals,
            "net_pnl_inr": None,
            "note": "Frozen 11d5.1.0 movement filter applied.",
        },
        {
            "comparator_name": "STRATEGY_PLUS_ML_PLUS_RISK",
            "signals_count": risk_approved_signals,
            "net_pnl_inr": net_pnl_inr,
            "note": "Full capital accounting and Phase 12 risk gates enforced.",
        },
    ]
