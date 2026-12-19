import math

from app.services.chart_patterns.base import ChartLifecycleEventRecord, ChartPatternResult
from app.services.chart_patterns.trendlines import project_trendline
from app.services.patterns.geometry import CandleBar

CONVERGING_OR_BOUNDED_PATTERNS = frozenset({
    "ASCENDING_TRIANGLE",
    "DESCENDING_TRIANGLE",
    "SYMMETRICAL_TRIANGLE",
    "RISING_WEDGE",
    "FALLING_WEDGE",
    "DIAMOND_TOP",
    "DIAMOND_BOTTOM",
    "RECTANGLE",
    "BROADENING_FORMATION",
    "BULL_FLAG",
    "BEAR_FLAG",
})


def projected_boundary_pair(pat: ChartPatternResult, bar_idx: int) -> tuple[float | None, float | None]:
    """Return raw projected (upper, lower) values for two-boundary patterns, or (None, None)."""
    if pat.boundaries and len(pat.boundaries) >= 2:
        b0 = pat.boundaries[0]
        if b0.boundary_name in ("UPPER_TRENDLINE", "CONVERGING_UPPER", "RESISTANCE"):
            b1 = pat.boundaries[1]
            u_val = project_trendline(b0.slope, b0.intercept, float(bar_idx))
            l_val = project_trendline(b1.slope, b1.intercept, float(bar_idx))
            return u_val, l_val
    return None, None


def _projected_levels(pat: ChartPatternResult, bar_idx: int) -> tuple[float | None, float | None]:
    """Project sloped boundaries to bar_idx, returning direction-aware (reference_boundary, invalidation_level)."""
    ref = pat.reference_boundary
    inv = pat.invalidation_level
    u_val, l_val = projected_boundary_pair(pat, bar_idx)
    if u_val is not None and l_val is not None:
        if pat.status == "CONFIRMED":
            if pat.breakout_direction == "BULLISH":
                return u_val, l_val
            if pat.breakout_direction == "BEARISH":
                return l_val, u_val
        if pat.direction_hypothesis == "BULLISH":
            return u_val, l_val
        if pat.direction_hypothesis == "BEARISH":
            return l_val, u_val
        return u_val, l_val
    if pat.boundaries and pat.boundaries[0].boundary_name == "NECKLINE":
        return project_trendline(pat.boundaries[0].slope, pat.boundaries[0].intercept, float(bar_idx)), inv
    return ref, inv


def evaluate_confirmation_and_retest(
    pat: ChartPatternResult,
    bar: CandleBar,
    bar_idx: int,
    atr: float | None,
    buffer_atr: float,
) -> ChartLifecycleEventRecord | None:
    """
    Evaluate completed candle close against frozen/projected pattern boundary.
    Wick-only breaches never confirm. Requires finite positive ATR for confirmation/retest.
    Preserves historical confirmation if post-confirmation failure occurs.
    """
    if bar.candle_close_time <= pat.detected_at:
        return None
    if pat.status in ("INVALIDATED", "EXPIRED", "UNAVAILABLE"):
        return None
    if atr is None or not math.isfinite(atr) or atr <= 0.0:
        return None

    buf = atr * buffer_atr
    ref, inv = _projected_levels(pat, bar_idx)

    # Post-confirmation monitoring (retest or post-confirmation failure)
    if pat.status == "CONFIRMED":
        if pat.retest_status == "RETEST_PENDING" and ref is not None:
            if pat.breakout_direction == "BULLISH":
                if bar.low <= ref + buf and bar.close > ref:
                    pat.retest_status = "RETEST_CONFIRMED"
                    return ChartLifecycleEventRecord(
                        pat.pattern_uid, "RETEST_CONFIRMED", bar.timestamp, bar.candle_close_time,
                        "CONFIRMED", "CONFIRMED", bar.close, ref, [f"retest_held_above={ref:.2f}"],
                    )
                if inv is not None and bar.close < inv - buf:
                    pat.retest_status = "RETEST_FAILED"
                    return ChartLifecycleEventRecord(
                        pat.pattern_uid, "POST_CONFIRMATION_FAILURE", bar.timestamp, bar.candle_close_time,
                        "CONFIRMED", "CONFIRMED", bar.close, inv, [f"post_confirm_close={bar.close:.2f} < inv={inv:.2f}"],
                    )
            elif pat.breakout_direction == "BEARISH":
                if bar.high >= ref - buf and bar.close < ref:
                    pat.retest_status = "RETEST_CONFIRMED"
                    return ChartLifecycleEventRecord(
                        pat.pattern_uid, "RETEST_CONFIRMED", bar.timestamp, bar.candle_close_time,
                        "CONFIRMED", "CONFIRMED", bar.close, ref, [f"retest_held_below={ref:.2f}"],
                    )
                if inv is not None and bar.close > inv + buf:
                    pat.retest_status = "RETEST_FAILED"
                    return ChartLifecycleEventRecord(
                        pat.pattern_uid, "POST_CONFIRMATION_FAILURE", bar.timestamp, bar.candle_close_time,
                        "CONFIRMED", "CONFIRMED", bar.close, inv, [f"post_confirm_close={bar.close:.2f} > inv={inv:.2f}"],
                    )
        return None

    # Pre-confirmation: PENDING_CONFIRMATION
    if ref is None:
        return None

    confirm_hit = False
    invalid_hit = False
    b_dir = None
    broken_boundary = ref
    opposite_boundary = inv

    if pat.direction_hypothesis == "BULLISH":
        confirm_hit = bar.close > ref + buf
        invalid_hit = inv is not None and bar.close < inv - buf
        b_dir = "BULLISH"
    elif pat.direction_hypothesis == "BEARISH":
        confirm_hit = bar.close < ref - buf
        invalid_hit = inv is not None and bar.close > inv + buf
        b_dir = "BEARISH"
    else:  # NEUTRAL: ref = upper, inv = lower
        if bar.close > ref + buf:
            confirm_hit = True
            b_dir = "BULLISH"
            broken_boundary = ref
            opposite_boundary = inv
        elif inv is not None and bar.close < inv - buf:
            confirm_hit = True
            b_dir = "BEARISH"
            broken_boundary = inv
            opposite_boundary = ref

    if confirm_hit and invalid_hit:
        pat.status = "INVALIDATED"
        pat.invalidated_at = bar.candle_close_time
        return ChartLifecycleEventRecord(
            pat.pattern_uid, "INVALIDATED", bar.timestamp, bar.candle_close_time,
            "PENDING_CONFIRMATION", "INVALIDATED", bar.close, inv, ["same_candle_conflict_invalidated"],
        )

    if invalid_hit:
        pat.status = "INVALIDATED"
        pat.invalidated_at = bar.candle_close_time
        return ChartLifecycleEventRecord(
            pat.pattern_uid, "INVALIDATED", bar.timestamp, bar.candle_close_time,
            "PENDING_CONFIRMATION", "INVALIDATED", bar.close, inv, [f"close={bar.close:.2f} breached invalidation={inv:.2f}"],
        )

    if confirm_hit:
        pat.status = "CONFIRMED"
        pat.confirmed_at = bar.candle_close_time
        pat.confirmed_bar_index = bar_idx
        pat.breakout_timestamp = bar.candle_close_time
        pat.breakout_direction = b_dir  # type: ignore[assignment]
        pat.retest_status = "RETEST_PENDING"
        pat.reference_boundary = broken_boundary
        pat.invalidation_level = opposite_boundary
        return ChartLifecycleEventRecord(
            pat.pattern_uid, "CONFIRMED", bar.timestamp, bar.candle_close_time,
            "PENDING_CONFIRMATION", "CONFIRMED", bar.close, broken_boundary, [f"close={bar.close:.2f} confirmed breakout ({b_dir})"],
        )

    return None
