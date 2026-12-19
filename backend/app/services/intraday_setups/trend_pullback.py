from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY


def detect_trend_pullback(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    feats = ctx["features"]
    struct_state = ctx.get("structure_state", "UNCERTAIN")
    if not feats or not feats.get("atr_14") or feats.get("ema_21") is None:
        return None
    atr = float(feats["atr_14"])
    if atr <= 0:
        return None
    ema21 = float(feats["ema_21"])
    ribbon = feats.get("ema_ribbon_alignment")
    bar = ctx["bar"]
    patterns = ctx.get("confirmed_patterns", [])

    p_min = float(params.get("pullback_atr_min", 0.30)) * atr
    p_max = float(params.get("pullback_atr_max", 2.00)) * atr

    if struct_state == "BULLISH" or ribbon == "BULLISH":
        dist = abs(bar.low - ema21)
        if p_min <= dist <= p_max and bar.close > ema21 and bar.close > bar.open:
            bull_pats = [p.pattern_name for p in patterns if p.direction == "BULLISH"]
            return {
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "reference_level": ema21,
                "confirmation_level": ema21,
                "invalidation_level": bar.low - atr * 0.5,
                "evidence": [
                    f"bullish_trend_pullback to ema_21={ema21:.2f} (struct={struct_state}, ribbon={ribbon})",
                    f"confirmed_bullish_patterns={bull_pats}" if bull_pats else "no_required_pattern",
                ],
            }

    if struct_state == "BEARISH" or ribbon == "BEARISH":
        dist = abs(bar.high - ema21)
        if p_min <= dist <= p_max and bar.close < ema21 and bar.close < bar.open:
            bear_pats = [p.pattern_name for p in patterns if p.direction == "BEARISH"]
            return {
                "direction": "BEARISH",
                "status": "CONFIRMED",
                "reference_level": ema21,
                "confirmation_level": ema21,
                "invalidation_level": bar.high + atr * 0.5,
                "evidence": [
                    f"bearish_trend_pullback to ema_21={ema21:.2f} (struct={struct_state}, ribbon={ribbon})",
                    f"confirmed_bearish_patterns={bear_pats}" if bear_pats else "no_required_pattern",
                ],
            }

    return None


SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="TREND_PULLBACK",
        setup_group="TREND_PIVOT",
        directional_hypothesis="ATR-normalized retracement into EMA21/structure followed by causal continuation",
        required_regime="TRENDING",
        required_data=("atr_14", "ema_21", "ema_ribbon_alignment"),
        version="1.0.0",
        description="Combines directional structure, EMA ribbon, ATR pullback, and Phase 5 pattern evidence.",
    ),
    detect_trend_pullback,
)
