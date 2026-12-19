from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import is_horizontal_level


def detect_rectangle(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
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

    h_tol = float(params.get("horizontal_tolerance_pct", 0.006))
    ok_res, res_lvl = is_horizontal_level([s.price for s in highs], h_tol)
    ok_sup, sup_lvl = is_horizontal_level([s.price for s in lows], h_tol)
    if not (ok_res and ok_sup) or res_lvl <= sup_lvl:
        return None

    height = res_lvl - sup_lvl
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    anchors = [
        *[ChartAnchorRecord("RESISTANCE_TOUCH", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index) for s in highs],
        *[ChartAnchorRecord("SUPPORT_TOUCH", s.uid, s.swing_type, s.price, s.pivot_timestamp, s.confirmation_timestamp, s.available_at, s.pivot_bar_index) for s in lows],
    ]
    boundaries = [
        ChartBoundaryRecord("RESISTANCE", 0.0, res_lvl, start_idx, end_idx, res_lvl, res_lvl, touches=len(highs)),
        ChartBoundaryRecord("SUPPORT", 0.0, sup_lvl, start_idx, end_idx, sup_lvl, sup_lvl, touches=len(lows)),
    ]
    return {
        "direction_hypothesis": "NEUTRAL",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": res_lvl,
        "invalidation_level": sup_lvl,
        "pattern_height": round(height, 4),
        "geometry_score": 0.8,
        "formation_start": all_s[0].pivot_timestamp,
        "formation_end": all_s[-1].pivot_timestamp,
        "evidence": [f"resistance={res_lvl:.2f},support={sup_lvl:.2f}", f"height_atr={height/atr:.2f}"],
    }


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("RECTANGLE", "CONTINUATION", "NEUTRAL", 4, "1.0.0", "Horizontal trading range with repeated support/resistance touches"),
    detect_rectangle,
)
