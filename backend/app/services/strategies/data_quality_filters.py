from datetime import datetime, timedelta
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
    features_5m: dict[str, Any] | None,
    market_context: dict[str, Any] | None,
    gates: StrategyQualityGatesConfig,
    research_profile: str = "SPOT_RESEARCH_BASELINE",
    as_of: datetime | None = None,
    derivatives_context: dict[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """
    Mandatory Phase 10.1 data-quality, freshness, and regime safety filter.
    Separates optional missing news/events from mandatory technical & volatility requirements.
    """
    reasons: list[str] = []

    if research_profile == "LIVE_EXECUTION_REQUIRED":
        reasons.append("LIVE_PROFILE_UNAVAILABLE_FYERS_DEFERRED")

    if gates.require_valid_bar and not is_valid_candle_bar(bar, timeframe):
        reasons.append("INVALID_PRICE_BAR")

    if gates.require_daily_and_1h_context:
        if not daily_features or (
            daily_features.get("ema_ribbon_alignment") is None and daily_features.get("supertrend_direction") is None
        ):
            reasons.append("MISSING_DAILY_CONTEXT")
        if not htf_features or (
            htf_features.get("ema_ribbon_alignment") is None and htf_features.get("supertrend_direction") is None
        ):
            reasons.append("MISSING_1H_CONTEXT")

    if gates.require_5m_features:
        if not features_5m or (
            features_5m.get("ema_ribbon_alignment") is None and features_5m.get("supertrend_direction") is None
        ):
            reasons.append("MISSING_5M_FEATURES")

    if gates.require_fresh_market_context:
        if market_context is None:
            reasons.append("MISSING_MARKET_CONTEXT")
        else:
            if market_context.get("data_quality") == "UNAVAILABLE":
                reasons.append("MARKET_CONTEXT_UNAVAILABLE")
            if market_context.get("volatility_regime") == "UNCERTAIN":
                reasons.append("VOLATILITY_REGIME_UNCERTAIN")
            ctx_as_of = market_context.get("as_of")
            if as_of is not None and isinstance(ctx_as_of, datetime):
                if (as_of - ctx_as_of) > timedelta(minutes=gates.max_market_context_age_minutes):
                    reasons.append("STALE_MARKET_CONTEXT")

    if market_context is not None:
        if gates.block_on_extreme_volatility and market_context.get("volatility_regime") == "EXTREME_VOLATILITY":
            reasons.append("BLOCKED_EXTREME_VOLATILITY")
        if gates.block_on_critical_event_risk and market_context.get("event_risk") == "CRITICAL":
            reasons.append("BLOCKED_CRITICAL_EVENT_RISK")

    if research_profile == "DERIVATIVES_ENRICHED_RESEARCH":
        if derivatives_context is None or derivatives_context.get("data_quality") == "UNAVAILABLE":
            reasons.append("MISSING_LAGGED_EOD_DERIVATIVES_CONTEXT")

    return len(reasons) == 0, reasons
