from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import convergence_ratio, divergence_ratio, fit_linear_trendline, project_trendline


def _detect_diamond(ctx: dict[str, Any], params: dict[str, Any], is_top: bool) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or len(swings) < 6:
        return None

    highs = [s for s in swings if s.swing_type == "SWING_HIGH"][-4:]
    lows = [s for s in swings if s.swing_type == "SWING_LOW"][-4:]
    if len(highs) < 3 or len(lows) < 3:
        return None

    all_s = sorted([*highs[:3], *lows[:3]], key=lambda s: s.pivot_bar_index)
    start_idx, end_idx = all_s[0].pivot_bar_index, all_s[-1].pivot_bar_index
    if not validate_swing_span(
        bars, start_idx, end_idx, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None
    if bar_idx > end_idx and not validate_swing_span(
        bars, end_idx, bar_idx, timeframe, 1, int(params["max_duration_bars"]), ctx["session_policy"]
    ):
        return None

    # Prior trend distinction: Diamond Top requires prior uptrend; Diamond Bottom requires prior downtrend
    pre_idx = max(0, start_idx - 5)
    if is_top and max(s.price for s in highs[:3]) < bars[pre_idx].low + atr * 0.5:
        return None
    if (not is_top) and bars[pre_idx].high - min(s.price for s in lows[:3]) < atr * 0.5:
        return None

    # First segment: broadening; second segment: converging
    u1_s, u1_i, _ = fit_linear_trendline([float(s.pivot_bar_index) for s in highs[:2]], [s.price for s in highs[:2]])
    l1_s, l1_i, _ = fit_linear_trendline([float(s.pivot_bar_index) for s in lows[:2]], [s.price for s in lows[:2]])
    u2_s, u2_i, _ = fit_linear_trendline([float(s.pivot_bar_index) for s in highs[1:3]], [s.price for s in highs[1:3]])
    l2_s, l2_i, _ = fit_linear_trendline([float(s.pivot_bar_index) for s in lows[1:3]], [s.price for s in lows[1:3]])

    div = divergence_ratio(u1_s, u1_i, l1_s, l1_i, float(start_idx), float(highs[1].pivot_bar_index))
    conv = convergence_ratio(u2_s, u2_i, l2_s, l2_i, float(highs[1].pivot_bar_index), float(end_idx))
    if div <= 0.05 or conv <= 0.05:
        return None

    height = max(s.price for s in highs[:3]) - min(s.price for s in lows[:3])
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    u_curr = project_trendline(u2_s, u2_i, float(bar_idx))
    l_curr = project_trendline(l2_s, l2_i, float(bar_idx))
    if u_curr <= l_curr:
        return None
    anchors = [
        ChartAnchorRecord("DIAMOND_ANCHOR", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index)
        for s in all_s
    ]
    boundaries = [
        ChartBoundaryRecord("CONVERGING_UPPER", u2_s, u2_i, highs[1].pivot_bar_index, end_idx, highs[1].price, u_curr, touches=2),
        ChartBoundaryRecord("CONVERGING_LOWER", l2_s, l2_i, lows[1].pivot_bar_index, end_idx, lows[1].price, l_curr, touches=2),
    ]
    return {
        "direction_hypothesis": "BEARISH" if is_top else "BULLISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": l_curr if is_top else u_curr,
        "invalidation_level": u_curr if is_top else l_curr,
        "pattern_height": round(height, 4),
        "geometry_score": round(min(1.0, (div + conv) * 0.5), 4),
        "formation_start": all_s[0].pivot_timestamp,
        "formation_end": all_s[-1].pivot_timestamp,
        "evidence": [f"broaden_div={div:.2f},converge={conv:.2f}"],
    }


def detect_diamond_top(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_diamond(ctx, params, is_top=True)


def detect_diamond_bottom(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_diamond(ctx, params, is_top=False)


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("DIAMOND_TOP", "ADVANCED", "BEARISH", 6, "1.0.0", "Broadening-then-converging top formation"),
    detect_diamond_top,
)
CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("DIAMOND_BOTTOM", "ADVANCED", "BULLISH", 6, "1.0.0", "Broadening-then-converging bottom formation"),
    detect_diamond_bottom,
)
