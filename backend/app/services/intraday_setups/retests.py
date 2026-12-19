from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY


def detect_breakout_retest(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bar = ctx["bar"]
    feats = ctx["features"]
    recent_breaks = ctx.get("recent_breaks", [])
    if not recent_breaks or not feats or not feats.get("atr_14"):
        return None
    atr = float(feats["atr_14"])
    tol = atr * float(params.get("retest_tolerance_atr", 0.35))

    for brk in reversed(recent_breaks):
        if brk.available_at >= bar.candle_close_time:
            continue
        lvl = brk.reference_level
        if brk.direction == "BULLISH" and bar.low <= lvl + tol and bar.close > lvl:
            return {
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": lvl - tol,
                "evidence": [f"retested bullish break level={lvl:.2f} and closed={bar.close:.2f}"],
            }
        if brk.direction == "BEARISH" and bar.high >= lvl - tol and bar.close < lvl:
            return {
                "direction": "BEARISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": lvl + tol,
                "evidence": [f"retested bearish break level={lvl:.2f} and closed={bar.close:.2f}"],
            }
    return None


def detect_false_breakout(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bar = ctx["bar"]
    recent_sweeps = ctx.get("recent_sweeps", [])
    for swp in reversed(recent_sweeps):
        if swp.available_at != bar.candle_close_time:
            continue
        lvl = swp.reference_level
        if swp.direction == "BEARISH":
            return {
                "direction": "BEARISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": swp.break_price or bar.high,
                "evidence": [f"false_breakout high-side sweep at {lvl:.2f} ({swp.sweep_kind})"],
            }
        if swp.direction == "BULLISH":
            return {
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": swp.break_price or bar.low,
                "evidence": [f"false_breakout low-side sweep at {lvl:.2f} ({swp.sweep_kind})"],
            }
    return None


SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="BREAKOUT_RETEST",
        setup_group="OPENING_RANGE_BREAKOUT",
        directional_hypothesis="Retest and hold of a recently confirmed structural break",
        required_regime="TRENDING",
        required_data=("atr_14", "structure_breaks"),
        version="1.0.0",
        description="Detects retest and rejection at a confirmed BOS/CHoCH reference level.",
    ),
    detect_breakout_retest,
)
SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="FALSE_BREAKOUT",
        setup_group="OPENING_RANGE_BREAKOUT",
        directional_hypothesis="Failed breakout returning inside known structural boundary",
        required_regime="ANY",
        required_data=("liquidity_sweeps",),
        version="1.0.0",
        description="Detects single or multi-candle failed breakout returning inside level.",
    ),
    detect_false_breakout,
)
