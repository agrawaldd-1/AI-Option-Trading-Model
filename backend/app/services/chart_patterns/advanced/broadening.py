from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import divergence_ratio, fit_linear_trendline, project_trendline


def detect_broadening_formation(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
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
    max_res = atr * float(params.get("max_residual_atr", 0.75))
    if u_res > max_res or l_res > max_res or not (u_slope > 0 and l_slope < 0):
        return None

    div = divergence_ratio(u_slope, u_int, l_slope, l_int, float(start_idx), float(end_idx))
    if div <= 0.10:
        return None

    u_curr = project_trendline(u_slope, u_int, float(bar_idx))
    l_curr = project_trendline(l_slope, l_int, float(bar_idx))
    height = u_curr - l_curr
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
    return {
        "direction_hypothesis": "NEUTRAL",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": u_curr,
        "invalidation_level": l_curr,
        "pattern_height": round(height, 4),
        "geometry_score": round(min(1.0, 0.5 + div * 0.4), 4),
        "formation_start": all_s[0].pivot_timestamp,
        "formation_end": all_s[-1].pivot_timestamp,
        "evidence": [f"divergence={div:.2f}"],
    }


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("BROADENING_FORMATION", "ADVANCED", "NEUTRAL", 4, "1.0.0", "Diverging rising highs and falling lows"),
    detect_broadening_formation,
)
