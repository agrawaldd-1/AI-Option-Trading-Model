from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import convergence_ratio, fit_linear_trendline, project_trendline


def _detect_wedge(ctx: dict[str, Any], params: dict[str, Any], rising: bool) -> dict[str, Any] | None:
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

    if rising:
        if not (u_slope > 0 and l_slope > 0 and l_slope > u_slope):
            return None
    else:
        if not (u_slope < 0 and l_slope < 0 and u_slope < l_slope):
            return None

    conv = convergence_ratio(u_slope, u_int, l_slope, l_int, float(start_idx), float(end_idx))
    if conv < float(params.get("min_convergence_ratio", 0.15)):
        return None

    u_end = project_trendline(u_slope, u_int, float(bar_idx))
    l_end = project_trendline(l_slope, l_int, float(bar_idx))
    height = project_trendline(u_slope, u_int, float(start_idx)) - project_trendline(l_slope, l_int, float(start_idx))
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    anchors = [
        *[ChartAnchorRecord("UPPER_TOUCH", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index) for s in highs],
        *[ChartAnchorRecord("LOWER_TOUCH", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index) for s in lows],
    ]
    boundaries = [
        ChartBoundaryRecord("UPPER_TRENDLINE", u_slope, u_int, start_idx, end_idx, project_trendline(u_slope, u_int, float(start_idx)), project_trendline(u_slope, u_int, float(end_idx)), round(u_res / atr, 4), len(highs)),
        ChartBoundaryRecord("LOWER_TRENDLINE", l_slope, l_int, start_idx, end_idx, project_trendline(l_slope, l_int, float(start_idx)), project_trendline(l_slope, l_int, float(end_idx)), round(l_res / atr, 4), len(lows)),
    ]
    return {
        "direction_hypothesis": "BEARISH" if rising else "BULLISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": l_end if rising else u_end,
        "invalidation_level": u_end if rising else l_end,
        "pattern_height": round(height, 4),
        "geometry_score": round(min(1.0, 0.5 + conv * 0.5), 4),
        "formation_start": all_s[0].pivot_timestamp,
        "formation_end": all_s[-1].pivot_timestamp,
        "evidence": [f"u_slope={u_slope:.4f},l_slope={l_slope:.4f}", f"convergence={conv:.2f}"],
    }


def detect_rising_wedge(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_wedge(ctx, params, rising=True)


def detect_falling_wedge(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_wedge(ctx, params, rising=False)


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("RISING_WEDGE", "REVERSAL", "BEARISH", 4, "1.0.0", "Both trendlines slope upward and converge"),
    detect_rising_wedge,
)
CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("FALLING_WEDGE", "REVERSAL", "BULLISH", 4, "1.0.0", "Both trendlines slope downward and converge"),
    detect_falling_wedge,
)
