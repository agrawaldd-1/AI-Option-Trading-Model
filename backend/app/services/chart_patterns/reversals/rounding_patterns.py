from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.geometry import fit_quadratic_curve
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span


def _detect_rounding(ctx: dict[str, Any], params: dict[str, Any], is_top: bool) -> dict[str, Any] | None:
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    swings = ctx["swings"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or len(swings) < 5:
        return None

    win_swings = swings[-6:]
    start_idx = win_swings[0].pivot_bar_index
    end_idx = bar_idx
    if not validate_swing_span(
        bars, start_idx, end_idx, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None

    sub = bars[start_idx : end_idx + 1]
    xs = [float(i) for i in range(len(sub))]
    ys = [b.close for b in sub]
    a, b_coef, c_coef, rmse = fit_quadratic_curve(xs, ys)
    if rmse > atr * float(params.get("max_curve_residual_atr", 0.80)):
        return None

    # Concave down (a < 0) for Rounding Top, concave up (a > 0) for Rounding Bottom
    if is_top and a >= -1e-4:
        return None
    if (not is_top) and a <= 1e-4:
        return None

    # Vertex must lie inside middle 60% of window (rejects isolated V/inverted-V)
    vertex_x = -b_coef / (2.0 * a)
    if not (0.20 * len(sub) <= vertex_x <= 0.80 * len(sub)):
        return None

    hi = max(b.high for b in sub)
    lo = min(b.low for b in sub)
    height = hi - lo
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    rim = min(sub[0].low, sub[-1].low) if is_top else max(sub[0].high, sub[-1].high)
    inv = hi if is_top else lo

    anchors = [
        ChartAnchorRecord("CURVE_SWING", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index)
        for s in win_swings
    ]
    boundaries = [
        ChartBoundaryRecord("RIM", 0.0, rim, start_idx, end_idx, rim, rim, round(rmse / atr, 4), len(win_swings)),
    ]
    score = round(max(0.1, min(1.0, 1.0 - rmse / max(height, 1e-6))), 4)
    return {
        "direction_hypothesis": "BEARISH" if is_top else "BULLISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": rim,
        "invalidation_level": inv,
        "pattern_height": round(height, 4),
        "geometry_score": score,
        "formation_start": sub[0].timestamp,
        "formation_end": sub[-1].timestamp,
        "evidence": [f"quad_a={a:.5f}", f"rmse_atr={rmse/atr:.2f}", f"rim={rim:.2f}"],
    }


def detect_rounding_top(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_rounding(ctx, params, is_top=True)


def detect_rounding_bottom(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_rounding(ctx, params, is_top=False)


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("ROUNDING_TOP", "REVERSAL", "BEARISH", 5, "1.0.0", "Gradual concave-down curved reversal"),
    detect_rounding_top,
)
CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("ROUNDING_BOTTOM", "REVERSAL", "BULLISH", 5, "1.0.0", "Gradual concave-up curved reversal"),
    detect_rounding_bottom,
)
