from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.geometry import pct_diff, symmetry_score
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span


def detect_double_bottom(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or len(swings) < 3:
        return None

    lows = [s for s in swings if s.swing_type == "SWING_LOW"]
    if len(lows) < 2:
        return None
    t2 = lows[-1]
    t1 = lows[-2]
    peaks = [s for s in swings if s.swing_type == "SWING_HIGH" and t1.pivot_bar_index < s.pivot_bar_index < t2.pivot_bar_index]
    if not peaks:
        return None
    peak = max(peaks, key=lambda s: s.price)

    if not validate_swing_span(
        bars, t1.pivot_bar_index, t2.pivot_bar_index, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None
    if bar_idx > t2.pivot_bar_index and not validate_swing_span(
        bars, t2.pivot_bar_index, bar_idx, timeframe, 1, int(params["max_duration_bars"]), ctx["session_policy"]
    ):
        return None

    tol_pct = float(params["peak_equality_tolerance_pct"])
    if pct_diff(t1.price, t2.price) > tol_pct:
        return None

    avg_trough = (t1.price + t2.price) / 2.0
    height = peak.price - avg_trough
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    # Prior downtrend check: meaningful decline into first trough
    pre_idx = max(0, t1.pivot_bar_index - 5)
    if bars[pre_idx].high - t1.price < atr * 0.5:
        return None

    neckline = peak.price
    lower_inv = min(t1.price, t2.price)
    if bars[bar_idx].close < lower_inv:
        return None

    anchors = [
        ChartAnchorRecord("LEFT_TROUGH", t1.uid, t1.swing_type, t1.price, t1.pivot_timestamp, t1.confirmation_timestamp, t1.available_at, t1.pivot_bar_index),
        ChartAnchorRecord("PEAK", peak.uid, peak.swing_type, peak.price, peak.pivot_timestamp, peak.confirmation_timestamp, peak.available_at, peak.pivot_bar_index),
        ChartAnchorRecord("RIGHT_TROUGH", t2.uid, t2.swing_type, t2.price, t2.pivot_timestamp, t2.confirmation_timestamp, t2.available_at, t2.pivot_bar_index),
    ]
    boundaries = [
        ChartBoundaryRecord("NECKLINE", 0.0, neckline, t1.pivot_bar_index, t2.pivot_bar_index, neckline, neckline, touches=1),
        ChartBoundaryRecord("LOWER_SUPPORT", 0.0, lower_inv, t1.pivot_bar_index, t2.pivot_bar_index, lower_inv, lower_inv, touches=2),
    ]
    eq_score = 1.0 - min(1.0, pct_diff(t1.price, t2.price) / max(tol_pct, 1e-6))
    sym = symmetry_score(peak.pivot_bar_index - t1.pivot_bar_index, t2.pivot_bar_index - peak.pivot_bar_index)
    score = round((eq_score * 0.6 + sym * 0.4), 4)
    return {
        "direction_hypothesis": "BULLISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": neckline,
        "invalidation_level": lower_inv,
        "pattern_height": round(height, 4),
        "geometry_score": score,
        "formation_start": t1.pivot_timestamp,
        "formation_end": t2.pivot_timestamp,
        "evidence": [f"troughs=({t1.price:.2f},{t2.price:.2f})", f"neckline={neckline:.2f}", f"height_atr={height/atr:.2f}"],
    }


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("DOUBLE_BOTTOM", "REVERSAL", "BULLISH", 3, "1.0.0", "Two troughs within tolerance separated by an intervening peak"),
    detect_double_bottom,
)
