from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import (
    convergence_ratio,
    fit_linear_trendline,
    is_horizontal_level,
    project_trendline,
    trendline_intersection_x,
)


def _detect_triangle(ctx: dict[str, Any], params: dict[str, Any], kind: str) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None:
        return None

    min_t = int(params.get("min_trendline_touches", 2))
    highs = [s for s in swings if s.swing_type == "SWING_HIGH"][-min_t:]
    lows = [s for s in swings if s.swing_type == "SWING_LOW"][-min_t:]
    if len(highs) < min_t or len(lows) < min_t:
        return None

    all_s = sorted([*highs, *lows], key=lambda s: s.pivot_bar_index)
    start_idx, end_idx = all_s[0].pivot_bar_index, all_s[-1].pivot_bar_index
    if not validate_swing_span(
        bars, start_idx, end_idx, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None

    u_slope, u_int, u_res = fit_linear_trendline([float(s.pivot_bar_index) for s in highs], [s.price for s in highs])
    l_slope, l_int, l_res = fit_linear_trendline([float(s.pivot_bar_index) for s in lows], [s.price for s in lows])
    max_res = atr * float(params.get("max_residual_atr", 0.65))
    if u_res > max_res or l_res > max_res:
        return None

    h_tol = float(params.get("horizontal_tolerance_pct") or 0.005)
    if kind == "ASCENDING":
        ok_h, res_lvl = is_horizontal_level([s.price for s in highs], h_tol)
        if not (ok_h and l_slope > 0):
            return None
        u_slope, u_int = 0.0, res_lvl
        direction = "BULLISH"
    elif kind == "DESCENDING":
        ok_h, sup_lvl = is_horizontal_level([s.price for s in lows], h_tol)
        if not (ok_h and u_slope < 0):
            return None
        l_slope, l_int = 0.0, sup_lvl
        direction = "BEARISH"
    else:  # SYMMETRICAL
        if not (u_slope < 0 and l_slope > 0):
            return None
        direction = "NEUTRAL"

    conv = convergence_ratio(u_slope, u_int, l_slope, l_int, float(start_idx), float(end_idx))
    if conv < float(params.get("min_convergence_ratio", 0.15)):
        return None

    apex_x = trendline_intersection_x(u_slope, u_int, l_slope, l_int)
    if apex_x is None or apex_x <= bar_idx:
        return None

    u_curr = project_trendline(u_slope, u_int, float(bar_idx))
    l_curr = project_trendline(l_slope, l_int, float(bar_idx))
    height = project_trendline(u_slope, u_int, float(start_idx)) - project_trendline(l_slope, l_int, float(start_idx))
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    anchors = [
        *[ChartAnchorRecord("UPPER_TOUCH", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index) for s in highs],
        *[ChartAnchorRecord("LOWER_TOUCH", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index) for s in lows],
    ]
    boundaries = [
        ChartBoundaryRecord("UPPER_TRENDLINE", u_slope, u_int, start_idx, end_idx, project_trendline(u_slope, u_int, float(start_idx)), u_curr, round(u_res / atr, 4), len(highs)),
        ChartBoundaryRecord("LOWER_TRENDLINE", l_slope, l_int, start_idx, end_idx, project_trendline(l_slope, l_int, float(start_idx)), l_curr, round(l_res / atr, 4), len(lows)),
    ]
    ref_b = u_curr if direction == "BULLISH" else (l_curr if direction == "BEARISH" else u_curr)
    inv_b = l_curr if direction == "BULLISH" else (u_curr if direction == "BEARISH" else l_curr)
    return {
        "direction_hypothesis": direction,
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": ref_b,
        "invalidation_level": inv_b,
        "pattern_height": round(height, 4),
        "geometry_score": round(min(1.0, 0.5 + conv * 0.5), 4),
        "formation_start": all_s[0].pivot_timestamp,
        "formation_end": all_s[-1].pivot_timestamp,
        "evidence": [f"{kind}_TRIANGLE", f"convergence={conv:.2f}", f"apex_bar={apex_x:.1f}"],
    }


def detect_ascending_triangle(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_triangle(ctx, params, "ASCENDING")


def detect_descending_triangle(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_triangle(ctx, params, "DESCENDING")


def detect_symmetrical_triangle(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_triangle(ctx, params, "SYMMETRICAL")


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("ASCENDING_TRIANGLE", "CONTINUATION", "BULLISH", 4, "1.0.0", "Horizontal resistance with rising lower trendline"),
    detect_ascending_triangle,
)
CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("DESCENDING_TRIANGLE", "CONTINUATION", "BEARISH", 4, "1.0.0", "Horizontal support with falling upper trendline"),
    detect_descending_triangle,
)
CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("SYMMETRICAL_TRIANGLE", "CONTINUATION", "NEUTRAL", 4, "1.0.0", "Converging falling upper and rising lower trendlines"),
    detect_symmetrical_triangle,
)
