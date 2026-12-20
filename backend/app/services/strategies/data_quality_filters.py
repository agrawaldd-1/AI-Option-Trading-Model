from typing import Any

from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.strategies.configuration import StrategyQualityGatesConfig


def check_mandatory_quality_gates(
    *,
    bar: CandleBar,
    timeframe: str,
    daily_features: dict[str, Any] | None,
    htf_features: dict[str, Any] | None,
    market_context: dict[str, Any] | None,
    gates: StrategyQualityGatesConfig,
) -> tuple[bool, list[str]]:
    """
    Mandatory Phase 10 data-quality & regime safety filter.
    Returns (passed, rejection_reasons).
    """
    reasons: list[str] = []
    if gates.require_valid_bar and not is_valid_candle_bar(bar, timeframe):
        reasons.append("INVALID_PRICE_BAR")

    if gates.require_daily_and_1h_context and (daily_features is None or htf_features is None):
        reasons.append("MISSING_HTF_CONTEXT")

    if market_context is not None:
        if market_context.get("data_quality") == "UNAVAILABLE":
            reasons.append("MARKET_CONTEXT_UNAVAILABLE")
        if gates.block_on_extreme_volatility and market_context.get("volatility_regime") == "EXTREME_VOLATILITY":
            reasons.append("BLOCKED_EXTREME_VOLATILITY")
        if gates.block_on_critical_event_risk and market_context.get("event_risk") == "CRITICAL":
            reasons.append("BLOCKED_CRITICAL_EVENT_RISK")

    return len(reasons) == 0, reasons
