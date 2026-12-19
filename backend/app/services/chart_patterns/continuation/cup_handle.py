from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.geometry import fit_quadratic_curve, pct_diff, retracement_ratio
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span


def detect_cup_and_handle(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or len(swings) < 5:
        return None

    highs = [s for s in swings if s.swing_type == "SWING_HIGH"]
    if len(highs) < 2:
        return None
    rim_l, rim_r = highs[-2], highs[-1]
    if rim_r.pivot_bar_index >= bar_idx - 2 or rim_r.available_at >= bars[bar_idx].candle_close_time:
        return None  # Need causal handle bars strictly after right-rim confirmation

    cup_lows = [s for s in swings if s.swing_type == "SWING_LOW" and rim_l.pivot_bar_index < s.pivot_bar_index < rim_r.pivot_bar_index]
    if not cup_lows:
        return None
    cup_bot = min(cup_lows, key=lambda s: s.price)

    cup_dur = rim_r.pivot_bar_index - rim_l.pivot_bar_index
    handle_dur = bar_idx - rim_r.pivot_bar_index
    if cup_dur < 6 or handle_dur < 3 or handle_dur > cup_dur:
        return None
    bot_pos = (cup_bot.pivot_bar_index - rim_l.pivot_bar_index) / max(1, cup_dur)
    if bot_pos < 0.15 or bot_pos > 0.85:
        return None

    if not validate_swing_span(
        bars, rim_l.pivot_bar_index, bar_idx, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None

    tol_pct = float(params.get("peak_equality_tolerance_pct", 0.012))
    if pct_diff(rim_l.price, rim_r.price) > tol_pct:
        return None

    rim_lvl = max(rim_l.price, rim_r.price)
    depth = rim_lvl - cup_bot.price
    if depth < atr * float(params["min_pattern_height_atr"]):
        return None

    cup_bars = bars[rim_l.pivot_bar_index : rim_r.pivot_bar_index + 1]
    a, b_coef, _, rmse = fit_quadratic_curve([float(i) for i in range(len(cup_bars))], [b.close for b in cup_bars])
    if a <= 1e-4 or rmse > atr * float(params.get("max_curve_residual_atr", 0.85)):
        return None

    handle_bars = bars[rim_r.pivot_bar_index : bar_idx + 1]
    handle_low = min(b.low for b in handle_bars)
    handle_ret = retracement_ratio(cup_bot.price, rim_lvl, handle_low)
    if handle_ret > float(params.get("max_handle_retracement_ratio", 0.45)):
        return None

    anchors = [
        ChartAnchorRecord("RIM_LEFT", rim_l.uid, rim_l.swing_type, rim_l.price, rim_l.pivot_timestamp, rim_l.confirmation_timestamp, rim_l.available_at, rim_l.pivot_bar_index),
        ChartAnchorRecord("CUP_BOTTOM", cup_bot.uid, cup_bot.swing_type, cup_bot.price, cup_bot.pivot_timestamp, cup_bot.confirmation_timestamp, cup_bot.available_at, cup_bot.pivot_bar_index),
        ChartAnchorRecord("RIM_RIGHT", rim_r.uid, rim_r.swing_type, rim_r.price, rim_r.pivot_timestamp, rim_r.confirmation_timestamp, rim_r.available_at, rim_r.pivot_bar_index),
    ]
    boundaries = [
        ChartBoundaryRecord("RIM", 0.0, rim_lvl, rim_l.pivot_bar_index, bar_idx, rim_lvl, rim_lvl, round(rmse / atr, 4), 2),
    ]
    return {
        "direction_hypothesis": "BULLISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": rim_lvl,
        "invalidation_level": handle_low,
        "pattern_height": round(depth, 4),
        "geometry_score": round(max(0.1, min(1.0, 1.0 - handle_ret)), 4),
        "formation_start": rim_l.pivot_timestamp,
        "formation_end": bars[bar_idx].timestamp,
        "evidence": [f"rim={rim_lvl:.2f},cup_depth={depth:.2f}", f"handle_ret={handle_ret:.2f}"],
    }


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("CUP_AND_HANDLE", "CONTINUATION", "BULLISH", 5, "1.0.0", "Rounded cup between equal rims followed by shallow handle"),
    detect_cup_and_handle,
)
