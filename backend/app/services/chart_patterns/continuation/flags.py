from typing import Any

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternDefinition
from app.services.chart_patterns.geometry import retracement_ratio
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.chart_patterns.trendlines import fit_linear_trendline, project_trendline


def _detect_flag(ctx: dict[str, Any], params: dict[str, Any], bullish: bool) -> dict[str, Any] | None:
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    timeframe = ctx["timeframe"]
    atr = ctx["atr"]
    if atr is None or bar_idx < 10:
        return None

    min_d = int(params["min_duration_bars"])
    max_d = int(params["max_duration_bars"])
    flag_len = min(10, max(4, min_d))
    pole_len = 5
    start_idx = bar_idx - flag_len - pole_len
    if start_idx < 0:
        return None
    if not validate_swing_span(bars, start_idx, bar_idx, timeframe, min_d, max_d, ctx["session_policy"]):
        return None

    pole_bars = bars[start_idx : start_idx + pole_len + 1]
    flag_bars = bars[start_idx + pole_len : bar_idx + 1]
    pole_start_p = pole_bars[0].low if bullish else pole_bars[0].high
    pole_end_p = pole_bars[-1].high if bullish else pole_bars[-1].low
    impulse = (pole_end_p - pole_start_p) if bullish else (pole_start_p - pole_end_p)
    if impulse < atr * float(params.get("min_impulse_atr", 2.0)):
        return None

    flag_pull = min(b.low for b in flag_bars) if bullish else max(b.high for b in flag_bars)
    ret = retracement_ratio(pole_start_p, pole_end_p, flag_pull)
    if ret > float(params.get("max_retracement_ratio", 0.50)):
        return None

    xs = [float(start_idx + pole_len + k) for k in range(len(flag_bars))]
    u_slope, u_int, u_res = fit_linear_trendline(xs, [b.high for b in flag_bars])
    l_slope, l_int, l_res = fit_linear_trendline(xs, [b.low for b in flag_bars])
    max_res = atr * float(params.get("max_residual_atr", 0.60))
    if u_res > max_res or l_res > max_res:
        return None

    # Bull flag slopes gently down or flat; Bear flag slopes gently up or flat
    if bullish and u_slope > 0.05 * atr:
        return None
    if (not bullish) and l_slope < -0.05 * atr:
        return None
    # Channel parallelism and compact consolidation width
    if abs(u_slope - l_slope) > 0.25 * atr:
        return None

    u_curr = project_trendline(u_slope, u_int, float(bar_idx))
    l_curr = project_trendline(l_slope, l_int, float(bar_idx))
    if u_curr <= l_curr or (u_curr - l_curr) > impulse * 0.75:
        return None
    f_start_i = start_idx + pole_len
    anchors = [
        ChartAnchorRecord("POLE_START", f"BAR:{pole_bars[0].timestamp.isoformat()}", "POLE", pole_start_p, pole_bars[0].timestamp, pole_bars[0].candle_close_time, pole_bars[0].candle_close_time, start_idx),
        ChartAnchorRecord("POLE_END", f"BAR:{pole_bars[-1].timestamp.isoformat()}", "POLE", pole_end_p, pole_bars[-1].timestamp, pole_bars[-1].candle_close_time, pole_bars[-1].candle_close_time, f_start_i),
    ]
    boundaries = [
        ChartBoundaryRecord("UPPER_TRENDLINE", u_slope, u_int, f_start_i, bar_idx, project_trendline(u_slope, u_int, float(f_start_i)), u_curr, round(u_res / atr, 4), len(flag_bars)),
        ChartBoundaryRecord("LOWER_TRENDLINE", l_slope, l_int, f_start_i, bar_idx, project_trendline(l_slope, l_int, float(f_start_i)), l_curr, round(l_res / atr, 4), len(flag_bars)),
    ]
    return {
        "direction_hypothesis": "BULLISH" if bullish else "BEARISH",
        "anchors": anchors,
        "boundaries": boundaries,
        "reference_boundary": u_curr if bullish else l_curr,
        "invalidation_level": l_curr if bullish else u_curr,
        "pattern_height": round(impulse, 4),
        "geometry_score": round(max(0.1, min(1.0, 1.0 - ret)), 4),
        "formation_start": pole_bars[0].timestamp,
        "formation_end": flag_bars[-1].timestamp,
        "evidence": [f"impulse_atr={impulse/atr:.2f}", f"retracement={ret:.2f}"],
    }


def detect_bull_flag(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_flag(ctx, params, bullish=True)


def detect_bear_flag(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    return _detect_flag(ctx, params, bullish=False)


CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("BULL_FLAG", "CONTINUATION", "BULLISH", 2, "1.0.0", "Bullish impulse pole followed by compact corrective channel"),
    detect_bull_flag,
)
CHART_PATTERN_REGISTRY.register(
    ChartPatternDefinition("BEAR_FLAG", "CONTINUATION", "BEARISH", 2, "1.0.0", "Bearish impulse pole followed by compact corrective channel"),
    detect_bear_flag,
)
