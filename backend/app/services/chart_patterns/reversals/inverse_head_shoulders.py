from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.geometry import pct_diff, symmetry_score
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import fit_linear_trendline, project_trendline


def detect_inverse_head_and_shoulders(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or len(swings) < 5:
        return None

    lows = [s for s in swings if s.swing_type == "SWING_LOW"]
    if len(lows) < 3:
        return None
    ls, hd, rs = lows[-3], lows[-2], lows[-1]

    p1s = [s for s in swings if s.swing_type == "SWING_HIGH" and ls.pivot_bar_index < s.pivot_bar_index < hd.pivot_bar_index]
    p2s = [s for s in swings if s.swing_type == "SWING_HIGH" and hd.pivot_bar_index < s.pivot_bar_index < rs.pivot_bar_index]
    if not p1s or not p2s:
        return None
    p1 = max(p1s, key=lambda s: s.price)
    p2 = max(p2s, key=lambda s: s.price)

    if not validate_swing_span(
        bars, ls.pivot_bar_index, rs.pivot_bar_index, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None
    if bar_idx > rs.pivot_bar_index and not validate_swing_span(
        bars, rs.pivot_bar_index, bar_idx, timeframe, 1, int(params["max_duration_bars"]), ctx["session_policy"]
    ):
        return None

    # Prior downtrend check before left shoulder
    pre_idx = max(0, ls.pivot_bar_index - 5)
    if bars[pre_idx].high - ls.price < atr * 0.3:
        return None

    prom = atr * float(params.get("min_head_prominence_atr", 0.5))
    if hd.price > min(ls.price, rs.price) - prom:
        return None

    sh_tol = float(params.get("shoulder_tolerance_pct", 0.012))
    if pct_diff(ls.price, rs.price) > sh_tol:
        return None

    slope, intercept, _ = fit_linear_trendline([float(p1.pivot_bar_index), float(p2.pivot_bar_index)], [p1.price, p2.price])
    neck_at_hd = project_trendline(slope, intercept, float(hd.pivot_bar_index))
    height = neck_at_hd - hd.price
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    neck_curr = project_trendline(slope, intercept, float(bar_idx))
    if bars[bar_idx].close < rs.price:
        return None

    anchors = [
        ChartAnchorRecord("LEFT_SHOULDER", ls.uid, ls.swing_type, ls.price, ls.pivot_timestamp, ls.confirmation_timestamp, ls.available_at, ls.pivot_bar_index),
        ChartAnchorRecord("NECK_LEFT", p1.uid, p1.swing_type, p1.price, p1.pivot_timestamp, p1.confirmation_timestamp, p1.available_at, p1.pivot_bar_index),
        ChartAnchorRecord("HEAD", hd.uid, hd.swing_type, hd.price, hd.pivot_timestamp, hd.confirmation_timestamp, hd.available_at, hd.pivot_bar_index),
        ChartAnchorRecord("NECK_RIGHT", p2.uid, p2.swing_type, p2.price, p2.pivot_timestamp, p2.confirmation_timestamp, p2.available_at, p2.pivot_bar_index),
        ChartAnchorRecord("RIGHT_SHOULDER", rs.uid, rs.swing_type, rs.price, rs.pivot_timestamp, rs.confirmation_timestamp, rs.available_at, rs.pivot_bar_index),
    ]
    boundaries = [
        ChartBoundaryRecord("NECKLINE", slope, intercept, p1.pivot_bar_index, rs.pivot_bar_index, p1.price, project_trendline(slope, intercept, float(rs.pivot_bar_index)), touches=2),
    ]
    sym = symmetry_score(hd.pivot_bar_index - ls.pivot_bar_index, rs.pivot_bar_index - hd.pivot_bar_index)
    score = round(min(1.0, sym * 0.5 + (1.0 - pct_diff(ls.price, rs.price) / max(sh_tol, 1e-6)) * 0.5), 4)
    return {
        "direction_hypothesis": "BULLISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": neck_curr,
        "invalidation_level": rs.price,
        "pattern_height": round(height, 4),
        "geometry_score": score,
        "formation_start": ls.pivot_timestamp,
        "formation_end": rs.pivot_timestamp,
        "evidence": [f"LS={ls.price:.2f},HEAD={hd.price:.2f},RS={rs.price:.2f}", f"neckline={neck_curr:.2f}"],
    }


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("INVERSE_HEAD_AND_SHOULDERS", "REVERSAL", "BULLISH", 5, "1.0.0", "Left shoulder, lower head, right shoulder with fitted neckline"),
    detect_inverse_head_and_shoulders,
)
