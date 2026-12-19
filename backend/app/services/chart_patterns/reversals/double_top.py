from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.geometry import pct_diff, symmetry_score
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span


def detect_double_top(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    swings = ctx["swings"]
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or len(swings) < 3:
        return None

    # Require High -> Low -> High
    highs = [s for s in swings if s.swing_type == "SWING_HIGH"]
    if len(highs) < 2:
        return None
    p2 = highs[-1]
    p1 = highs[-2]
    troughs = [s for s in swings if s.swing_type == "SWING_LOW" and p1.pivot_bar_index < s.pivot_bar_index < p2.pivot_bar_index]
    if not troughs:
        return None
    trough = min(troughs, key=lambda s: s.price)

    if not validate_swing_span(
        bars, p1.pivot_bar_index, p2.pivot_bar_index, timeframe,
        int(params["min_duration_bars"]), int(params["max_duration_bars"]), ctx["session_policy"],
    ):
        return None
    if bar_idx > p2.pivot_bar_index and not validate_swing_span(
        bars, p2.pivot_bar_index, bar_idx, timeframe, 1, int(params["max_duration_bars"]), ctx["session_policy"]
    ):
        return None

    tol_pct = float(params["peak_equality_tolerance_pct"])
    if pct_diff(p1.price, p2.price) > tol_pct:
        return None

    avg_peak = (p1.price + p2.price) / 2.0
    height = avg_peak - trough.price
    if height < atr * float(params["min_pattern_height_atr"]):
        return None

    # Prior uptrend check: meaningful rise into first peak
    pre_idx = max(0, p1.pivot_bar_index - 5)
    if p1.price < bars[pre_idx].low + atr * 0.5:
        return None

    neckline = trough.price
    upper_inv = max(p1.price, p2.price)
    if bars[bar_idx].close > upper_inv:
        return None

    anchors = [
        ChartAnchorRecord("LEFT_PEAK", p1.uid, p1.swing_type, p1.price, p1.pivot_timestamp, p1.confirmation_timestamp, p1.available_at, p1.pivot_bar_index),
        ChartAnchorRecord("TROUGH", trough.uid, trough.swing_type, trough.price, trough.pivot_timestamp, trough.confirmation_timestamp, trough.available_at, trough.pivot_bar_index),
        ChartAnchorRecord("RIGHT_PEAK", p2.uid, p2.swing_type, p2.price, p2.pivot_timestamp, p2.confirmation_timestamp, p2.available_at, p2.pivot_bar_index),
    ]
    boundaries = [
        ChartBoundaryRecord("NECKLINE", 0.0, neckline, p1.pivot_bar_index, p2.pivot_bar_index, neckline, neckline, touches=1),
        ChartBoundaryRecord("UPPER_RESISTANCE", 0.0, upper_inv, p1.pivot_bar_index, p2.pivot_bar_index, upper_inv, upper_inv, touches=2),
    ]
    eq_score = 1.0 - min(1.0, pct_diff(p1.price, p2.price) / max(tol_pct, 1e-6))
    sym = symmetry_score(trough.pivot_bar_index - p1.pivot_bar_index, p2.pivot_bar_index - trough.pivot_bar_index)
    score = round((eq_score * 0.6 + sym * 0.4), 4)
    return {
        "direction_hypothesis": "BEARISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": neckline,
        "invalidation_level": upper_inv,
        "pattern_height": round(height, 4),
        "geometry_score": score,
        "formation_start": p1.pivot_timestamp,
        "formation_end": p2.pivot_timestamp,
        "evidence": [f"peaks=({p1.price:.2f},{p2.price:.2f})", f"neckline={neckline:.2f}", f"height_atr={height/atr:.2f}"],
    }


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("DOUBLE_TOP", "REVERSAL", "BEARISH", 3, "1.0.0", "Two peaks within tolerance separated by an intervening trough"),
    detect_double_top,
)
