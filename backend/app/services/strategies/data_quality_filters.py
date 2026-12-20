from datetime import date, datetime, timedelta
from typing import Any

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.services.patterns.geometry import IST, CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.strategies.configuration import ResearchProfileConfig, StrategyQualityGatesConfig


def _trading_days_between(start_d: date, end_d: date) -> int:
    if end_d <= start_d:
        return 0
    cnt = 0
    cur = start_d + timedelta(days=1)
    while cur <= end_d:
        if is_nse_trading_day(cur):
            cnt += 1
        cur += timedelta(days=1)
    return cnt


def _validate_feature_block(
    feat: dict[str, Any] | None,
    *,
    label: str,
    as_of: datetime | None,
    max_trading_days: int | None = None,
    max_minutes: int | None = None,
    allow_prev_session_close_morning: bool = False,
) -> list[str]:
    if not feat or (feat.get("ema_ribbon_alignment") is None and feat.get("supertrend_direction") is None):
        return [f"MISSING_{label}_CONTEXT"]

    q_st = feat.get("_quality_status")
    if q_st in ("INVALID", "UNAVAILABLE", "QUARANTINED"):
        return [f"INVALID_{label}_CONTEXT"]

    f_avail = feat.get("_available_at")
    if as_of is not None and isinstance(f_avail, datetime):
        if f_avail > as_of:
            return [f"FUTURE_{label}_CONTEXT"]
        as_of_ist = as_of.astimezone(IST)
        f_ist = f_avail.astimezone(IST)
        if max_trading_days is not None:
            if _trading_days_between(f_ist.date(), as_of_ist.date()) > max_trading_days:
                return [f"STALE_{label}_CONTEXT"]
        if max_minutes is not None:
            if f_ist.date() == as_of_ist.date():
                if (as_of - f_avail) > timedelta(minutes=max_minutes):
                    return [f"STALE_{label}_CONTEXT"]
            elif allow_prev_session_close_morning:
                # Allow previous trading session's 15:30 IST bar before first 1H bar closes (10:15 IST)
                td_diff = _trading_days_between(f_ist.date(), as_of_ist.date())
                if td_diff > 1 or (td_diff == 1 and as_of_ist.hour >= 10 and as_of_ist.minute >= 20):
                    return [f"STALE_{label}_CONTEXT"]
            else:
                return [f"STALE_{label}_CONTEXT"]
    return []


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
    research_profiles: dict[str, ResearchProfileConfig] | None = None,
    as_of: datetime | None = None,
    derivatives_context: dict[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """
    Mandatory Phase 10.2 data-quality, calendar freshness, provenance, and regime safety filter.
    Rejects future-available, invalid, stale, and incomplete mandatory inputs.
    """
    reasons: list[str] = []

    if research_profiles:
        prof = research_profiles.get(research_profile)
        if prof is None:
            reasons.append("UNRECOGNIZED_RESEARCH_PROFILE")
        elif not prof.enabled:
            reasons.append(
                "LIVE_PROFILE_UNAVAILABLE_FYERS_DEFERRED"
                if prof.require_live_execution_feed
                else "DISABLED_RESEARCH_PROFILE"
            )
    elif research_profile == "LIVE_EXECUTION_REQUIRED":
        reasons.append("LIVE_PROFILE_UNAVAILABLE_FYERS_DEFERRED")

    if gates.require_valid_bar and not is_valid_candle_bar(bar, timeframe):
        reasons.append("INVALID_PRICE_BAR")

    if gates.require_daily_and_1h_context:
        reasons.extend(
            _validate_feature_block(
                daily_features,
                label="DAILY",
                as_of=as_of,
                max_trading_days=gates.max_daily_feature_age_trading_days,
            )
        )
        reasons.extend(
            _validate_feature_block(
                htf_features,
                label="1H",
                as_of=as_of,
                max_minutes=gates.max_1h_feature_age_minutes,
                allow_prev_session_close_morning=True,
            )
        )

    if gates.require_5m_features:
        reasons.extend(
            _validate_feature_block(
                features_5m,
                label="5M",
                as_of=as_of,
                max_minutes=gates.max_5m_feature_age_minutes,
            )
        )

    if gates.require_fresh_market_context:
        if market_context is None:
            reasons.append("MISSING_MARKET_CONTEXT")
        else:
            dq = market_context.get("data_quality")
            if dq in ("UNAVAILABLE", "INVALID", "QUARANTINED"):
                reasons.append(f"MARKET_CONTEXT_{dq}")
            if market_context.get("volatility_regime") == "UNCERTAIN":
                reasons.append("VOLATILITY_REGIME_UNCERTAIN")
            ctx_as_of = market_context.get("as_of")
            if as_of is not None and isinstance(ctx_as_of, datetime):
                if ctx_as_of > as_of:
                    reasons.append("FUTURE_MARKET_CONTEXT")
                elif (as_of - ctx_as_of) > timedelta(minutes=gates.max_market_context_age_minutes):
                    reasons.append("STALE_MARKET_CONTEXT")

    if market_context is not None:
        if gates.block_on_extreme_volatility and market_context.get("volatility_regime") == "EXTREME_VOLATILITY":
            reasons.append("BLOCKED_EXTREME_VOLATILITY")
        if gates.block_on_critical_event_risk and market_context.get("event_risk") == "CRITICAL":
            reasons.append("BLOCKED_CRITICAL_EVENT_RISK")

    if research_profile == "DERIVATIVES_ENRICHED_RESEARCH":
        if derivatives_context is None:
            reasons.append("MISSING_LAGGED_EOD_DERIVATIVES_CONTEXT")
        else:
            dq = derivatives_context.get("data_quality")
            if dq in ("UNAVAILABLE", "INVALID", "QUARANTINED"):
                reasons.append(f"DERIVATIVES_CONTEXT_{dq}")
            if derivatives_context.get("pcr_oi") is None or derivatives_context.get("atm_iv") is None:
                reasons.append("INCOMPLETE_DERIVATIVES_METRICS")
            d_avail = derivatives_context.get("available_at")
            if as_of is not None and isinstance(d_avail, datetime):
                if d_avail > as_of:
                    reasons.append("FUTURE_DERIVATIVES_CONTEXT")
                else:
                    as_of_d = as_of.astimezone(IST).date()
                    d_date = derivatives_context.get("trading_date") or d_avail.astimezone(IST).date()
                    if _trading_days_between(d_date, as_of_d) > gates.max_eod_derivatives_lag_trading_sessions:
                        reasons.append("STALE_DERIVATIVES_CONTEXT")
                    exp_d = derivatives_context.get("expiry")
                    if isinstance(exp_d, date) and exp_d < as_of_d:
                        reasons.append("EXPIRED_DERIVATIVES_CONTEXT")

    return len(reasons) == 0, reasons
