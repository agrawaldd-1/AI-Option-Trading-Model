from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY


def detect_cpr_breakout(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    feats = ctx["features"]
    if not feats or feats.get("cpr_top") is None or feats.get("cpr_bottom") is None:
        return None
    top = float(feats["cpr_top"])
    bot = float(feats["cpr_bottom"])
    atr = float(feats["atr_14"]) if feats.get("atr_14") else 0.0
    min_brk = atr * float(params.get("min_break_atr", 0.10))
    bar = ctx["bar"]
    prev_bar = ctx.get("prev_bar")

    if bar.close > top + min_brk and (prev_bar is None or prev_bar.close <= top + min_brk):
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": top,
            "confirmation_level": top,
            "invalidation_level": bot,
            "evidence": [f"close={bar.close:.2f} > cpr_top={top:.2f}"],
        }
    if bar.close < bot - min_brk and (prev_bar is None or prev_bar.close >= bot - min_brk):
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": bot,
            "confirmation_level": bot,
            "invalidation_level": top,
            "evidence": [f"close={bar.close:.2f} < cpr_bottom={bot:.2f}"],
        }
    return None


def detect_pivot_point_rejection(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    feats = ctx["features"]
    if not feats:
        return None
    atr = float(feats["atr_14"]) if feats.get("atr_14") else 1.0
    prox = atr * float(params.get("level_proximity_atr", 0.25))
    bar = ctx["bar"]

    for name in ("pivot", "s1", "s2", "r1", "r2"):
        val = feats.get(name)
        if val is None:
            continue
        lvl = float(val)
        if bar.low <= lvl + prox and bar.close > lvl and bar.close > bar.open:
            return {
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": lvl - prox,
                "evidence": [f"bullish_rejection at {name}={lvl:.2f}, close={bar.close:.2f}"],
            }
        if bar.high >= lvl - prox and bar.close < lvl and bar.close < bar.open:
            return {
                "direction": "BEARISH",
                "status": "CONFIRMED",
                "reference_level": lvl,
                "confirmation_level": lvl,
                "invalidation_level": lvl + prox,
                "evidence": [f"bearish_rejection at {name}={lvl:.2f}, close={bar.close:.2f}"],
            }
    return None


SETUP_REGISTRY.register(
    SetupDefinition("CPR_BREAKOUT", "TREND_PIVOT", "Close outside Central Pivot Range", "ANY", ("cpr_top", "cpr_bottom", "atr_14"), "1.0.0", "Breakout above CPR top or below CPR bottom."),
    detect_cpr_breakout,
)
SETUP_REGISTRY.register(
    SetupDefinition("PIVOT_POINT_REJECTION", "TREND_PIVOT", "Rejection at classic pivot/support/resistance level", "ANY", ("pivot", "r1", "s1", "atr_14"), "1.0.0", "Objective rejection at prior-session Pivot/R1/R2/S1/S2."),
    detect_pivot_point_rejection,
)
