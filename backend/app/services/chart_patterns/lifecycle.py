from app.services.chart_patterns.base import ChartLifecycleEventRecord, ChartPatternResult
from app.services.chart_patterns.confirmation import evaluate_confirmation_and_retest
from app.services.patterns.geometry import IST, CandleBar


def update_chart_pattern_lifecycle(
    pat: ChartPatternResult,
    bar: CandleBar,
    bar_idx: int,
    atr: float | None,
    buffer_atr: float,
    session_policy: str,
) -> ChartLifecycleEventRecord | None:
    """Update a tracked chart pattern's lifecycle (expiration, confirmation, invalidation, retest)."""
    if pat.status in ("INVALIDATED", "EXPIRED", "UNAVAILABLE"):
        return None
    if bar.candle_close_time <= pat.detected_at:
        return None

    if pat.status == "PENDING_CONFIRMATION":
        if pat.timeframe != "1d" and session_policy == "strict_same_session":
            if bar.timestamp.astimezone(IST).date() != pat.detected_at.astimezone(IST).date():
                pat.status = "EXPIRED"
                pat.expired_at = bar.candle_close_time
                return ChartLifecycleEventRecord(
                    pat.pattern_uid, "EXPIRED", bar.timestamp, bar.candle_close_time,
                    "PENDING_CONFIRMATION", "EXPIRED", bar.close, pat.reference_boundary, ["expired_at_session_boundary"],
                )

        bars_elapsed = bar_idx - pat.detected_bar_index
        if bars_elapsed > pat.confirmation_window or bars_elapsed > pat.max_formation_age_bars:
            pat.status = "EXPIRED"
            pat.expired_at = bar.candle_close_time
            return ChartLifecycleEventRecord(
                pat.pattern_uid, "EXPIRED", bar.timestamp, bar.candle_close_time,
                "PENDING_CONFIRMATION", "EXPIRED", bar.close, pat.reference_boundary, [f"expired after {bars_elapsed} bars"],
            )

    return evaluate_confirmation_and_retest(pat, bar, bar_idx, atr, buffer_atr)
