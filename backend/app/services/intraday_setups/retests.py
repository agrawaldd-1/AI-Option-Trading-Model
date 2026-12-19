from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY
from app.services.patterns.geometry import IST


def detect_breakout_retest(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    bar = ctx["bar"]
    timeframe = ctx["timeframe"]
    feats = ctx["features"]
    recent_breaks = ctx.get("recent_breaks", [])
    break_bar_indices = ctx.get("break_bar_indices", {})
    used_breaks: set[str] = ctx.get("used_retest_break_uids", set())

    if not recent_breaks or not feats or not feats.get("atr_14"):
        return None
    atr = float(feats["atr_14"])
    if atr <= 0:
        return None
    tol = atr * float(params.get("retest_tolerance_atr", 0.35))
    lookback = int(params.get("lookback_break_bars", 12))
    curr_date = bar.timestamp.astimezone(IST).date()

    for brk in reversed(recent_breaks):
        if brk.available_at >= bar.candle_close_time:
            continue
        if brk.uid in used_breaks:
            continue
        if timeframe != "1d" and brk.available_at.astimezone(IST).date() != curr_date:
            continue
        brk_idx = break_bar_indices.get(brk.uid)
        if brk_idx is None or (bar_idx - brk_idx) > lookback or (bar_idx - brk_idx) < 1:
            continue

        lvl = brk.reference_level
        # Reject breakout if already invalidated between brk_idx+1 and bar_idx-1
        intervening = bars[brk_idx + 1 : bar_idx]
        if brk.direction == "BULLISH":
            if any(b.close < lvl - tol for b in intervening):
                continue
            if bar.low <= lvl + tol and bar.close > lvl:
                return {
                    "direction": "BULLISH",
                    "status": "CONFIRMED",
                    "reference_level": lvl,
                    "confirmation_level": lvl,
                    "invalidation_level": lvl - tol,
                    "episode_key": brk.uid,
                    "evidence": [f"retested bullish break {brk.uid} level={lvl:.2f} and closed={bar.close:.2f}"],
                }
        elif brk.direction == "BEARISH":
            if any(b.close > lvl + tol for b in intervening):
                continue
            if bar.high >= lvl - tol and bar.close < lvl:
                return {
                    "direction": "BEARISH",
                    "status": "CONFIRMED",
                    "reference_level": lvl,
                    "confirmation_level": lvl,
                    "invalidation_level": lvl + tol,
                    "episode_key": brk.uid,
                    "evidence": [f"retested bearish break {brk.uid} level={lvl:.2f} and closed={bar.close:.2f}"],
                }
    return None


def detect_false_breakout(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bar = ctx["bar"]
    recent_sweeps = ctx.get("recent_sweeps", [])
    used_sweeps: set[tuple[str, str]] = ctx.get("used_false_break_keys", set())

    for swp in reversed(recent_sweeps):
        if swp.available_at != bar.candle_close_time:
            continue
        ep_key = (str(swp.reference_swing_uid or swp.reference_level), swp.direction)
        if ep_key in used_sweeps:
            continue
        lvl = swp.reference_level
        if swp.direction == "BEARISH":
            return {
                "direction": "BEARISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": swp.break_price or bar.high,
                "episode_key": ep_key,
                "evidence": [f"false_breakout high-side sweep at {lvl:.2f} ({swp.sweep_kind})"],
            }
        if swp.direction == "BULLISH":
            return {
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": swp.break_price or bar.low,
                "episode_key": ep_key,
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
        version="1.0.1",
        description="Detects retest and rejection at a confirmed BOS/CHoCH within lookback and session.",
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
        version="1.0.1",
        description="Detects single or multi-candle failed breakout returning inside level (episode-deduplicated).",
    ),
    detect_false_breakout,
)
