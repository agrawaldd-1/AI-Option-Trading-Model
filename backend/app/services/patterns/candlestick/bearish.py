from typing import Any

from app.services.patterns.base import PatternDefinition
from app.services.patterns.geometry import check_prior_trend, compute_candle_geometry
from app.services.patterns.registry import PATTERN_REGISTRY


def _prior_trend_evidence(trailing: list[Any], expected: str, lookback: int, required: bool) -> list[str]:
    ok = check_prior_trend(trailing, expected, lookback)
    if not required:
        return [f"prior_trend={expected.lower()}_{'present' if ok else 'absent'} (optional)"]
    return [
        f"prior_trend={'SUPPORTIVE' if ok else 'ABSENT'}",
        f"traditional_qualification={'True' if ok else 'False'}",
    ]


def detect_shooting_star(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b = ctx["bars"][-1]
    trailing = ctx["trailing"]
    g = compute_candle_geometry(b, trailing)
    if g.candle_range <= 0 or g.real_body <= 0:
        return False, None, []

    max_body = float(params.get("max_body_to_range", 0.35))
    min_uw_body = float(params.get("min_upper_wick_to_body", 2.0))
    max_lw = float(params.get("max_lower_wick_to_range", 0.15))

    if g.body_ratio <= max_body and (g.upper_wick / g.real_body) >= min_uw_body and g.lower_wick_ratio <= max_lw:
        score = round(min(1.0, g.upper_wick_ratio + (1.0 - g.body_ratio) * 0.3), 4)
        trend_ev = _prior_trend_evidence(
            trailing, "UPTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_uptrend", True))
        )
        return True, score, [
            f"body_ratio={g.body_ratio:.2f} <= {max_body}",
            f"upper_wick/body={g.upper_wick / g.real_body:.2f} >= {min_uw_body}",
            *trend_ev,
        ]
    return False, None, []


def detect_bearish_engulfing(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2, trailing)
    if g1.direction != "BULLISH" or g2.direction != "BEARISH" or g2.candle_range <= 0:
        return False, None, []

    tol = float(params.get("engulf_tolerance", 0.0)) * g1.real_body
    min_body = float(params.get("min_body_to_range", 0.45))
    if g2.body_ratio >= min_body and b2.open >= (b1.close - tol) and b2.close <= (b1.open + tol) and g2.real_body > g1.real_body:
        trend_ev = _prior_trend_evidence(
            trailing, "UPTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_uptrend", True))
        )
        return True, round(min(1.0, g2.body_ratio * 0.8), 4), [
            f"c1_bullish_body={g1.real_body:.2f}, c2_bearish_body={g2.real_body:.2f}",
            *trend_ev,
        ]
    return False, None, []


def detect_evening_star(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2, b3 = ctx["bars"][-3], ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2, g3 = compute_candle_geometry(b1), compute_candle_geometry(b2), compute_candle_geometry(b3)
    if g1.direction != "BULLISH" or g3.direction != "BEARISH":
        return False, None, []
    if g1.candle_range <= 0 or g2.candle_range <= 0 or g3.candle_range <= 0:
        return False, None, []

    min_c1 = float(params.get("min_first_body_to_range", 0.50))
    max_star = float(params.get("max_star_body_to_range", 0.30))
    min_dec = float(params.get("min_decline_ratio", 0.50))
    c1_midpoint = b1.close - g1.real_body * min_dec
    gap_ok = True if ctx.get("gap_policy", "intraday_relaxed") == "intraday_relaxed" else (min(b2.open, b2.close) > b1.close)

    if g1.body_ratio >= min_c1 and g2.body_ratio <= max_star and b3.close <= c1_midpoint and gap_ok:
        trend_ev = _prior_trend_evidence(
            trailing, "UPTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_uptrend", True))
        )
        return True, round(min(1.0, (g1.body_ratio + g3.body_ratio) * 0.5), 4), [
            f"c3_close={b3.close:.2f} <= midpoint={c1_midpoint:.2f}",
            *trend_ev,
        ]
    return False, None, []


def detect_three_black_crows(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2, b3 = ctx["bars"][-3], ctx["bars"][-2], ctx["bars"][-1]
    gs = [compute_candle_geometry(b) for b in (b1, b2, b3)]
    min_body = float(params.get("min_body_to_range", 0.55))
    max_lw = float(params.get("max_lower_wick_to_range", 0.25))
    if any(g.direction != "BEARISH" or g.body_ratio < min_body or g.lower_wick_ratio > max_lw for g in gs):
        return False, None, []
    if b2.close < b1.close and b3.close < b2.close and b2.open <= b1.open and b3.open <= b2.open:
        return True, round(sum(g.body_ratio for g in gs) / 3.0, 4), [
            "3 consecutive bearish bodies with falling closes and controlled lower wicks"
        ]
    return False, None, []


def detect_dark_cloud_cover(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2)
    if g1.direction != "BULLISH" or g2.direction != "BEARISH" or g1.candle_range <= 0:
        return False, None, []

    min_c1 = float(params.get("min_first_body_to_range", 0.50))
    min_pen = float(params.get("min_penetration_ratio", 0.50))
    midpoint = b1.close - g1.real_body * min_pen
    open_above = b2.open > b1.high if ctx.get("gap_policy", "intraday_relaxed") == "strict_gap" else b2.open >= b1.close
    if g1.body_ratio >= min_c1 and open_above and b1.open < b2.close <= midpoint:
        trend_ev = _prior_trend_evidence(
            trailing, "UPTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_uptrend", True))
        )
        return True, round(min(1.0, g2.body_ratio), 4), [
            f"c2_close={b2.close:.2f} declined >= {min_pen*100:.0f}% into c1 body",
            *trend_ev,
        ]
    return False, None, []


def detect_bearish_marubozu(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b = ctx["bars"][-1]
    trailing = ctx["trailing"]
    g = compute_candle_geometry(b, trailing)
    if g.direction != "BEARISH" or g.candle_range <= 0:
        return False, None, []
    min_body = float(params.get("min_body_to_range", 0.85))
    max_uw = float(params.get("max_upper_wick_to_range", 0.08))
    max_lw = float(params.get("max_lower_wick_to_range", 0.08))
    min_rel = float(params.get("min_relative_body", 1.1))
    rel_ok = True if g.relative_body_size is None else g.relative_body_size >= min_rel
    if g.body_ratio >= min_body and g.upper_wick_ratio <= max_uw and g.lower_wick_ratio <= max_lw and rel_ok:
        return True, round(g.body_ratio, 4), [f"body_ratio={g.body_ratio:.2f} >= {min_body}"]
    return False, None, []


def detect_tweezer_top(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2)
    if g1.direction != "BULLISH" or g2.direction != "BEARISH" or b1.high <= 0:
        return False, None, []

    tol_pct = float(params.get("high_tolerance_pct", 0.0015))
    max_cl = float(params.get("max_second_close_location", 0.45))
    high_diff = abs(b1.high - b2.high) / b1.high
    if high_diff <= tol_pct and g2.close_location <= max_cl:
        trend_ev = _prior_trend_evidence(
            trailing, "UPTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_uptrend", True))
        )
        return True, round(min(1.0, 1.0 - g2.close_location), 4), [
            f"high_diff_pct={high_diff:.5f} <= {tol_pct}",
            *trend_ev,
        ]
    return False, None, []


def detect_bearish_harami(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2)
    if g1.direction != "BULLISH" or g2.direction != "BEARISH" or g1.real_body <= 0:
        return False, None, []

    min_c1 = float(params.get("min_first_body_to_range", 0.50))
    max_ratio = float(params.get("max_second_to_first_body", 0.60))
    contained = b2.open <= b1.close and b2.close >= b1.open
    if g1.body_ratio >= min_c1 and contained and (g2.real_body / g1.real_body) <= max_ratio:
        trend_ev = _prior_trend_evidence(
            trailing, "UPTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_uptrend", True))
        )
        return True, round(min(1.0, 1.0 - (g2.real_body / g1.real_body) * 0.5), 4), [
            f"c2_body={g2.real_body:.2f} contained inside c1_body={g1.real_body:.2f}",
            *trend_ev,
        ]
    return False, None, []


BEARISH_PATTERNS = [
    (PatternDefinition("SHOOTING_STAR", "candlestick_bearish", "BEARISH", 1, "1.0.0", "Small body near low with long upper wick"), detect_shooting_star),
    (PatternDefinition("BEARISH_ENGULFING", "candlestick_bearish", "BEARISH", 2, "1.0.0", "Bearish body engulfs prior bullish body"), detect_bearish_engulfing),
    (PatternDefinition("EVENING_STAR", "candlestick_bearish", "BEARISH", 3, "1.0.0", "3-bar bullish, small star, bearish decline"), detect_evening_star),
    (PatternDefinition("THREE_BLACK_CROWS", "candlestick_bearish", "BEARISH", 3, "1.0.0", "3 consecutive strong bearish candles"), detect_three_black_crows),
    (PatternDefinition("DARK_CLOUD_COVER", "candlestick_bearish", "BEARISH", 2, "1.0.0", "Bearish close penetrates >50% of prior bullish body"), detect_dark_cloud_cover),
    (PatternDefinition("BEARISH_MARUBOZU", "candlestick_bearish", "BEARISH", 1, "1.0.0", "Large bearish body with minimal wicks"), detect_bearish_marubozu),
    (PatternDefinition("TWEEZER_TOP", "candlestick_bearish", "BEARISH", 2, "1.0.0", "Matching highs followed by bearish rejection"), detect_tweezer_top),
    (PatternDefinition("BEARISH_HARAMI", "candlestick_bearish", "BEARISH", 2, "1.0.0", "Small bearish body contained in prior bullish body"), detect_bearish_harami),
]

for _defn, _fn in BEARISH_PATTERNS:
    PATTERN_REGISTRY.register(_defn, _fn)
