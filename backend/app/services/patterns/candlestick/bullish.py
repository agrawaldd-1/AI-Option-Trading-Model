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


def detect_hammer(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    bars = ctx["bars"]
    trailing = ctx["trailing"]
    b = bars[-1]
    g = compute_candle_geometry(b, trailing)
    if g.candle_range <= 0 or g.real_body <= 0:
        return False, None, []

    max_body = float(params.get("max_body_to_range", 0.35))
    min_lw_body = float(params.get("min_lower_wick_to_body", 2.0))
    max_uw = float(params.get("max_upper_wick_to_range", 0.15))

    if g.body_ratio <= max_body and (g.lower_wick / g.real_body) >= min_lw_body and g.upper_wick_ratio <= max_uw:
        score = round(min(1.0, (g.lower_wick / g.candle_range) + (1.0 - g.body_ratio) * 0.3), 4)
        trend_ev = _prior_trend_evidence(
            trailing, "DOWNTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_downtrend", True))
        )
        return True, score, [
            f"body_ratio={g.body_ratio:.2f} <= {max_body}",
            f"lower_wick/body={g.lower_wick / g.real_body:.2f} >= {min_lw_body}",
            f"upper_wick_ratio={g.upper_wick_ratio:.2f} <= {max_uw}",
            *trend_ev,
        ]
    return False, None, []


def detect_bullish_engulfing(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1 = compute_candle_geometry(b1)
    g2 = compute_candle_geometry(b2, trailing)
    if g1.direction != "BEARISH" or g2.direction != "BULLISH" or g2.candle_range <= 0:
        return False, None, []

    tol = float(params.get("engulf_tolerance", 0.0)) * g1.real_body
    min_body = float(params.get("min_body_to_range", 0.45))
    if g2.body_ratio >= min_body and b2.open <= (b1.close + tol) and b2.close >= (b1.open - tol) and g2.real_body > g1.real_body:
        score = round(min(1.0, g2.body_ratio * 0.6 + min(g2.real_body / max(g1.real_body, 1e-6), 2.0) * 0.2), 4)
        trend_ev = _prior_trend_evidence(
            trailing, "DOWNTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_downtrend", True))
        )
        return True, score, [
            f"c1_bearish_body={g1.real_body:.2f}, c2_bullish_body={g2.real_body:.2f}",
            f"c2_body_ratio={g2.body_ratio:.2f} >= {min_body}",
            *trend_ev,
        ]
    return False, None, []


def detect_morning_star(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2, b3 = ctx["bars"][-3], ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2, g3 = compute_candle_geometry(b1), compute_candle_geometry(b2), compute_candle_geometry(b3)
    if g1.direction != "BEARISH" or g3.direction != "BULLISH":
        return False, None, []
    if g1.candle_range <= 0 or g2.candle_range <= 0 or g3.candle_range <= 0:
        return False, None, []

    min_c1 = float(params.get("min_first_body_to_range", 0.50))
    max_star = float(params.get("max_star_body_to_range", 0.30))
    min_rec = float(params.get("min_recovery_ratio", 0.50))
    c1_midpoint = b1.close + g1.real_body * min_rec
    gap_ok = True if ctx.get("gap_policy", "intraday_relaxed") == "intraday_relaxed" else (max(b2.open, b2.close) < b1.close)

    if g1.body_ratio >= min_c1 and g2.body_ratio <= max_star and b3.close >= c1_midpoint and gap_ok:
        trend_ev = _prior_trend_evidence(
            trailing, "DOWNTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_downtrend", True))
        )
        return True, round(min(1.0, (g1.body_ratio + g3.body_ratio) * 0.5), 4), [
            f"c1_body_ratio={g1.body_ratio:.2f}",
            f"star_body_ratio={g2.body_ratio:.2f}",
            f"c3_close={b3.close:.2f} >= midpoint={c1_midpoint:.2f}",
            *trend_ev,
        ]
    return False, None, []


def detect_three_white_soldiers(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2, b3 = ctx["bars"][-3], ctx["bars"][-2], ctx["bars"][-1]
    gs = [compute_candle_geometry(b) for b in (b1, b2, b3)]
    min_body = float(params.get("min_body_to_range", 0.55))
    max_uw = float(params.get("max_upper_wick_to_range", 0.25))
    if any(g.direction != "BULLISH" or g.body_ratio < min_body or g.upper_wick_ratio > max_uw for g in gs):
        return False, None, []
    if b2.close > b1.close and b3.close > b2.close and b2.open >= b1.open and b3.open >= b2.open:
        return True, round(sum(g.body_ratio for g in gs) / 3.0, 4), [
            "3 consecutive bullish bodies with rising closes and controlled upper wicks"
        ]
    return False, None, []


def detect_piercing_line(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2)
    if g1.direction != "BEARISH" or g2.direction != "BULLISH" or g1.candle_range <= 0:
        return False, None, []

    min_c1 = float(params.get("min_first_body_to_range", 0.50))
    min_pen = float(params.get("min_penetration_ratio", 0.50))
    midpoint = b1.close + g1.real_body * min_pen
    open_below = b2.open < b1.low if ctx.get("gap_policy", "intraday_relaxed") == "strict_gap" else b2.open <= b1.close
    if g1.body_ratio >= min_c1 and open_below and midpoint <= b2.close < b1.open:
        trend_ev = _prior_trend_evidence(
            trailing, "DOWNTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_downtrend", True))
        )
        return True, round(min(1.0, g2.body_ratio), 4), [
            f"c2_close={b2.close:.2f} penetrated >= {min_pen*100:.0f}% of c1 body",
            *trend_ev,
        ]
    return False, None, []


def detect_bullish_marubozu(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b = ctx["bars"][-1]
    trailing = ctx["trailing"]
    g = compute_candle_geometry(b, trailing)
    if g.direction != "BULLISH" or g.candle_range <= 0:
        return False, None, []
    min_body = float(params.get("min_body_to_range", 0.85))
    max_uw = float(params.get("max_upper_wick_to_range", 0.08))
    max_lw = float(params.get("max_lower_wick_to_range", 0.08))
    min_rel = float(params.get("min_relative_body", 1.1))
    rel_ok = True if g.relative_body_size is None else g.relative_body_size >= min_rel
    if g.body_ratio >= min_body and g.upper_wick_ratio <= max_uw and g.lower_wick_ratio <= max_lw and rel_ok:
        return True, round(g.body_ratio, 4), [
            f"body_ratio={g.body_ratio:.2f} >= {min_body}",
            f"upper_wick={g.upper_wick_ratio:.2f}, lower_wick={g.lower_wick_ratio:.2f}",
        ]
    return False, None, []


def detect_tweezer_bottom(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2)
    if g1.direction != "BEARISH" or g2.direction != "BULLISH" or b1.low <= 0:
        return False, None, []

    tol_pct = float(params.get("low_tolerance_pct", 0.0015))
    min_cl = float(params.get("min_second_close_location", 0.55))
    low_diff = abs(b1.low - b2.low) / b1.low
    if low_diff <= tol_pct and g2.close_location >= min_cl:
        trend_ev = _prior_trend_evidence(
            trailing, "DOWNTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_downtrend", True))
        )
        return True, round(min(1.0, g2.close_location), 4), [
            f"low_diff_pct={low_diff:.5f} <= {tol_pct}",
            f"c2_close_location={g2.close_location:.2f}",
            *trend_ev,
        ]
    return False, None, []


def detect_bullish_harami(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    trailing = ctx["trailing"]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2)
    if g1.direction != "BEARISH" or g2.direction != "BULLISH" or g1.real_body <= 0:
        return False, None, []

    min_c1 = float(params.get("min_first_body_to_range", 0.50))
    max_ratio = float(params.get("max_second_to_first_body", 0.60))
    contained = b2.open >= b1.close and b2.close <= b1.open
    if g1.body_ratio >= min_c1 and contained and (g2.real_body / g1.real_body) <= max_ratio:
        trend_ev = _prior_trend_evidence(
            trailing, "DOWNTREND", int(ctx.get("prior_trend_lookback", 5)), bool(params.get("require_prior_downtrend", True))
        )
        return True, round(min(1.0, 1.0 - (g2.real_body / g1.real_body) * 0.5), 4), [
            f"c2_body={g2.real_body:.2f} contained inside c1_body={g1.real_body:.2f}",
            *trend_ev,
        ]
    return False, None, []


BULLISH_PATTERNS = [
    (PatternDefinition("HAMMER", "candlestick_bullish", "BULLISH", 1, "1.0.0", "Small body near high with long lower wick"), detect_hammer),
    (PatternDefinition("BULLISH_ENGULFING", "candlestick_bullish", "BULLISH", 2, "1.0.0", "Bullish body engulfs prior bearish body"), detect_bullish_engulfing),
    (PatternDefinition("MORNING_STAR", "candlestick_bullish", "BULLISH", 3, "1.0.0", "3-bar bearish, small star, bullish recovery"), detect_morning_star),
    (PatternDefinition("THREE_WHITE_SOLDIERS", "candlestick_bullish", "BULLISH", 3, "1.0.0", "3 consecutive strong bullish candles"), detect_three_white_soldiers),
    (PatternDefinition("PIERCING_LINE", "candlestick_bullish", "BULLISH", 2, "1.0.0", "Bullish close penetrates >50% of prior bearish body"), detect_piercing_line),
    (PatternDefinition("BULLISH_MARUBOZU", "candlestick_bullish", "BULLISH", 1, "1.0.0", "Large bullish body with minimal wicks"), detect_bullish_marubozu),
    (PatternDefinition("TWEEZER_BOTTOM", "candlestick_bullish", "BULLISH", 2, "1.0.0", "Matching lows followed by bullish rejection"), detect_tweezer_bottom),
    (PatternDefinition("BULLISH_HARAMI", "candlestick_bullish", "BULLISH", 2, "1.0.0", "Small bullish body contained in prior bearish body"), detect_bullish_harami),
]

for _defn, _fn in BULLISH_PATTERNS:
    PATTERN_REGISTRY.register(_defn, _fn)
