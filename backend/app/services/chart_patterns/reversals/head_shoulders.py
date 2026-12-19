from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.geometry import pct_diff, symmetry_score
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import fit_linear_trendline, project_trendline


def detect_head_and_shoulders(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or len(swings) < 5:
        return None

    highs = [s for s in swings if s.swing_type == "SWING_HIGH"]
    if len(highs) < 3:
        return None
    ls, hd, rs = highs[-3], highs[-2], highs[-1]

    t1s = [s for s in swings if s.swing_type == "SWING_LOW" and ls.pivot_bar_index < s.pivot_bar_index < hd.pivot_bar_index]
    t2s = [s for s in swings if s.swing_type == "SWING_LOW" and hd.pivot_bar_index < s.pivot_bar_index < rs.pivot_bar_index]
    if not t1s or not t2s:
        return None
    t1 = min(t1s, key=lambda s: s.price)
    t2 = min(t2s, key=lambda s: s.price)

    if not validate_swing_span(
        bars, ls.pivot_bar_index, rs.pivot_bar_index, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None
    if bar_idx > rs.pivot_bar_index and not validate_swing_span(
        bars, rs.pivot_bar_index, bar_idx, timeframe, 1, int(params["max_duration_bars"]), ctx["session_policy"]
    ):
        return None

    # Prior uptrend check before left shoulder
    pre_idx = max(0, ls.pivot_bar_index - 5)
    if ls.price < bars[pre_idx].low + atr * 0.3:
        return None

    prom = atr * float(params.get("min_head_prominence_atr", 0.5))
    if hd.price < max(ls.price, rs.price) + prom:
        return None

    sh_tol = float(params.get("shoulder_tolerance_pct", 0.012))
    if pct_diff(ls.price, rs.price) > sh_tol:
        return None

    slope, intercept, _ = fit_linear_trendline([float(t1.pivot_bar_index), float(t2.pivot_bar_index)], [t1.price, t2.price])
    neck_at_hd = project_trendline(slope, intercept, float(hd.pivot_bar_index))
    height = hd.price - neck_at_hd
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    neck_curr = project_trendline(slope, intercept, float(bar_idx))
    if bars[bar_idx].close > rs.price:
        return None

    anchors = [
        ChartAnchorRecord("LEFT_SHOULDER", ls.uid, ls.swing_type, ls.price, ls.pivot_timestamp, ls.confirmation_timestamp, ls.available_at, ls.pivot_bar_index),
        ChartAnchorRecord("NECK_LEFT", t1.uid, t1.swing_type, t1.price, t1.pivot_timestamp, t1.confirmation_timestamp, t1.available_at, t1.pivot_bar_index),
        ChartAnchorRecord("HEAD", hd.uid, hd.swing_type, hd.price, hd.pivot_timestamp, hd.confirmation_timestamp, hd.available_at, hd.pivot_bar_index),
        ChartAnchorRecord("NECK_RIGHT", t2.uid, t2.swing_type, t2.price, t2.pivot_timestamp, t2.confirmation_timestamp, t2.available_at, t2.pivot_bar_index),
        ChartAnchorRecord("RIGHT_SHOULDER", rs.uid, rs.swing_type, rs.price, rs.pivot_timestamp, rs.confirmation_timestamp, rs.available_at, rs.pivot_bar_index),
    ]
    boundaries = [
        ChartBoundaryRecord("NECKLINE", slope, intercept, t1.pivot_bar_index, rs.pivot_bar_index, t1.price, project_trendline(slope, intercept, float(rs.pivot_bar_index)), touches=2),
    ]
    sym = symmetry_score(hd.pivot_bar_index - ls.pivot_bar_index, rs.pivot_bar_index - hd.pivot_bar_index)
    score = round(min(1.0, sym * 0.5 + (1.0 - pct_diff(ls.price, rs.price) / max(sh_tol, 1e-6)) * 0.5), 4)
    return {
        "direction_hypothesis": "BEARISH",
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
    ChartPatternDefinition("HEAD_AND_SHOULDERS", "REVERSAL", "BEARISH", 5, "1.0.0", "Left shoulder, higher head, right shoulder with fitted neckline"),
    detect_head_and_shoulders,
)
