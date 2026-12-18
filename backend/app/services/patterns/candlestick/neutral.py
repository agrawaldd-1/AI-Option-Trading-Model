from typing import Any

from app.services.patterns.base import PatternDefinition
from app.services.patterns.geometry import compute_candle_geometry
from app.services.patterns.registry import PATTERN_REGISTRY


def detect_doji(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b = ctx["bars"][-1]
    g = compute_candle_geometry(b)
    if g.candle_range <= 0:
        return False, None, []
    max_body = float(params.get("max_body_to_range", 0.10))
    if g.body_ratio <= max_body:
        return True, round(1.0 - g.body_ratio, 4), [f"body_ratio={g.body_ratio:.3f} <= {max_body}"]
    return False, None, []


def detect_dragonfly_doji(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b = ctx["bars"][-1]
    g = compute_candle_geometry(b)
    if g.candle_range <= 0:
        return False, None, []
    max_body = float(params.get("max_body_to_range", 0.12))
    min_lw = float(params.get("min_lower_wick_to_range", 0.65))
    max_uw = float(params.get("max_upper_wick_to_range", 0.15))
    if g.body_ratio <= max_body and g.lower_wick_ratio >= min_lw and g.upper_wick_ratio <= max_uw:
        return True, round(g.lower_wick_ratio, 4), [
            f"body_ratio={g.body_ratio:.3f}, lower_wick_ratio={g.lower_wick_ratio:.2f}"
        ]
    return False, None, []


def detect_gravestone_doji(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b = ctx["bars"][-1]
    g = compute_candle_geometry(b)
    if g.candle_range <= 0:
        return False, None, []
    max_body = float(params.get("max_body_to_range", 0.12))
    min_uw = float(params.get("min_upper_wick_to_range", 0.65))
    max_lw = float(params.get("max_lower_wick_to_range", 0.15))
    if g.body_ratio <= max_body and g.upper_wick_ratio >= min_uw and g.lower_wick_ratio <= max_lw:
        return True, round(g.upper_wick_ratio, 4), [
            f"body_ratio={g.body_ratio:.3f}, upper_wick_ratio={g.upper_wick_ratio:.2f}"
        ]
    return False, None, []


def detect_spinning_top(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b = ctx["bars"][-1]
    g = compute_candle_geometry(b)
    if g.candle_range <= 0:
        return False, None, []
    min_body = float(params.get("min_body_to_range", 0.10))
    max_body = float(params.get("max_body_to_range", 0.35))
    min_uw = float(params.get("min_upper_wick_to_range", 0.25))
    min_lw = float(params.get("min_lower_wick_to_range", 0.25))
    if min_body <= g.body_ratio <= max_body and g.upper_wick_ratio >= min_uw and g.lower_wick_ratio >= min_lw:
        return True, round(min(1.0, (g.upper_wick_ratio + g.lower_wick_ratio)), 4), [
            f"body_ratio={g.body_ratio:.2f}, upper={g.upper_wick_ratio:.2f}, lower={g.lower_wick_ratio:.2f}"
        ]
    return False, None, []


def detect_inside_bar(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    if (b1.high - b1.low) <= 0:
        return False, None, []
    if b2.high <= b1.high and b2.low >= b1.low and (b2.high < b1.high or b2.low > b1.low):
        ratio = (b2.high - b2.low) / (b1.high - b1.low)
        return True, round(1.0 - ratio * 0.5, 4), [
            f"c2_range=[{b2.low:.2f},{b2.high:.2f}] inside c1_range=[{b1.low:.2f},{b1.high:.2f}]"
        ]
    return False, None, []


def detect_outside_bar(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    if (b2.high - b2.low) <= 0:
        return False, None, []
    if b2.high > b1.high and b2.low < b1.low:
        return True, 0.8, [
            f"c2_range=[{b2.low:.2f},{b2.high:.2f}] engulfs c1_range=[{b1.low:.2f},{b1.high:.2f}]"
        ]
    return False, None, []


def detect_harami_cross(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, float | None, list[str]]:
    b1, b2 = ctx["bars"][-2], ctx["bars"][-1]
    g1, g2 = compute_candle_geometry(b1), compute_candle_geometry(b2)
    if g1.candle_range <= 0 or g2.candle_range <= 0:
        return False, None, []
    min_c1 = float(params.get("min_first_body_to_range", 0.50))
    max_doji = float(params.get("max_doji_body_to_range", 0.10))
    c1_body_hi = max(b1.open, b1.close)
    c1_body_lo = min(b1.open, b1.close)
    contained = max(b2.open, b2.close) <= c1_body_hi and min(b2.open, b2.close) >= c1_body_lo
    if g1.body_ratio >= min_c1 and g2.body_ratio <= max_doji and contained:
        return True, round(1.0 - g2.body_ratio, 4), [
            f"doji_body_ratio={g2.body_ratio:.3f} inside c1_body"
        ]
    return False, None, []


NEUTRAL_PATTERNS = [
    (PatternDefinition("DOJI", "candlestick_neutral", "NEUTRAL", 1, "1.0.0", "Open and close approximately equal"), detect_doji),
    (PatternDefinition("DRAGONFLY_DOJI", "candlestick_neutral", "NEUTRAL", 1, "1.0.0", "Doji near candle high with long lower wick"), detect_dragonfly_doji),
    (PatternDefinition("GRAVESTONE_DOJI", "candlestick_neutral", "NEUTRAL", 1, "1.0.0", "Doji near candle low with long upper wick"), detect_gravestone_doji),
    (PatternDefinition("SPINNING_TOP", "candlestick_neutral", "NEUTRAL", 1, "1.0.0", "Small body with balanced upper and lower wicks"), detect_spinning_top),
    (PatternDefinition("INSIDE_BAR", "candlestick_neutral", "NEUTRAL", 2, "1.0.0", "Current candle range contained within prior candle"), detect_inside_bar),
    (PatternDefinition("OUTSIDE_BAR", "candlestick_neutral", "NEUTRAL", 2, "1.0.0", "Current candle range exceeds both ends of prior candle"), detect_outside_bar),
    (PatternDefinition("HARAMI_CROSS", "candlestick_neutral", "NEUTRAL", 2, "1.0.0", "Doji contained inside prior substantial candle body"), detect_harami_cross),
]

for _defn, _fn in NEUTRAL_PATTERNS:
    PATTERN_REGISTRY.register(_defn, _fn)
