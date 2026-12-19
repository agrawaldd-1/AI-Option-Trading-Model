from datetime import time

from app.services.chart_patterns.base import ChartLifecycleEventRecord, ChartPatternResult
from app.services.chart_patterns.confirmation import (
    CONVERGING_OR_BOUNDED_PATTERNS,
    evaluate_confirmation_and_retest,
    projected_boundary_pair,
)
from app.services.patterns.geometry import IST, CandleBar

_SESSION_CLOSE_IST = time(15, 30)


def update_chart_pattern_lifecycle(
    pat: ChartPatternResult,
    bar: CandleBar,
    bar_idx: int,
    atr: float | None,
    buffer_atr: float,
    session_policy: str,
) -> ChartLifecycleEventRecord | None:
    """Update a tracked chart pattern's lifecycle (expiration, apex/boundary integrity, confirmation, invalidation, retest)."""
    if pat.status in ("INVALIDATED", "EXPIRED", "UNAVAILABLE"):
        return None
    if bar.candle_close_time <= pat.detected_at:
        return None

    if pat.status == "PENDING_CONFIRMATION":
        if pat.timeframe != "1d" and session_policy == "strict_same_session":
            bar_close_ist = bar.candle_close_time.astimezone(IST)
            if bar.timestamp.astimezone(IST).date() != pat.detected_at.astimezone(IST).date():
                pat.status = "EXPIRED"
                pat.expired_at = bar.candle_close_time
                return ChartLifecycleEventRecord(
                    pat.pattern_uid, "EXPIRED", bar.timestamp, bar.candle_close_time,
                    "PENDING_CONFIRMATION", "EXPIRED", bar.close, pat.reference_boundary, ["expired_at_session_boundary"],
                )

        # Apex / boundary crossing expiration for bounded & converging formations
        if pat.pattern_type in CONVERGING_OR_BOUNDED_PATTERNS:
            u_val, l_val = projected_boundary_pair(pat, bar_idx)
            if u_val is not None and l_val is not None and u_val <= l_val:
                pat.status = "EXPIRED"
                pat.expired_at = bar.candle_close_time
                return ChartLifecycleEventRecord(
                    pat.pattern_uid, "EXPIRED", bar.timestamp, bar.candle_close_time,
                    "PENDING_CONFIRMATION", "EXPIRED", bar.close, pat.reference_boundary,
                    [f"apex_reached_or_boundaries_crossed: upper={u_val:.2f} <= lower={l_val:.2f}"],
                )

        bars_elapsed = bar_idx - pat.detected_bar_index
        if bars_elapsed > pat.confirmation_window or bars_elapsed > pat.max_formation_age_bars:
            pat.status = "EXPIRED"
            pat.expired_at = bar.candle_close_time
            return ChartLifecycleEventRecord(
                pat.pattern_uid, "EXPIRED", bar.timestamp, bar.candle_close_time,
                "PENDING_CONFIRMATION", "EXPIRED", bar.close, pat.reference_boundary, [f"expired after {bars_elapsed} bars"],
            )

        ev = evaluate_confirmation_and_retest(pat, bar, bar_idx, atr, buffer_atr)
        if ev is None and pat.status == "PENDING_CONFIRMATION" and pat.timeframe != "1d" and session_policy == "strict_same_session":
            if bar.candle_close_time.astimezone(IST).time() >= _SESSION_CLOSE_IST:
                pat.status = "EXPIRED"
                pat.expired_at = bar.candle_close_time
                return ChartLifecycleEventRecord(
                    pat.pattern_uid, "EXPIRED", bar.timestamp, bar.candle_close_time,
                    "PENDING_CONFIRMATION", "EXPIRED", bar.close, pat.reference_boundary, ["expired_at_session_close_1530"],
                )
        return ev

    # CONFIRMED: enforce retest_window measured from confirmed_bar_index before evaluating retest
    if pat.status == "CONFIRMED" and pat.retest_status == "RETEST_PENDING":
        if pat.confirmed_bar_index is not None and (bar_idx - pat.confirmed_bar_index) > pat.retest_window:
            pat.retest_status = "RETEST_EXPIRED"
            return ChartLifecycleEventRecord(
                pat.pattern_uid, "RETEST_EXPIRED", bar.timestamp, bar.candle_close_time,
                "CONFIRMED", "CONFIRMED", bar.close, pat.reference_boundary,
                [f"retest_window_expired_after_{bar_idx - pat.confirmed_bar_index}_bars"],
            )

    return evaluate_confirmation_and_retest(pat, bar, bar_idx, atr, buffer_atr)
