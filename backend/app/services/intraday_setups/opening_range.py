from datetime import time
from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY
from app.services.patterns.geometry import IST


def detect_opening_range_breakout(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bar = ctx["bar"]
    feats = ctx["features"]
    if not feats:
        return None
    orh = feats.get("orh_15")
    orl = feats.get("orl_15")
    atr = feats.get("atr_14")
    if orh is None or orl is None or atr is None:
        return None
    if bar.candle_close_time.astimezone(IST).time() <= time(9, 30):
        return None

    orh_f, orl_f, atr_f = float(orh), float(orl), float(atr)
    if atr_f <= 0:
        return None
    min_break = atr_f * float(params.get("min_break_atr", 0.10))

    orb_active = ctx.get("orb_active_side")
    if bar.close > orh_f + min_break:
        if orb_active == "BULLISH":
            return None
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": orh_f,
            "confirmation_level": orh_f,
            "invalidation_level": orl_f,
            "episode_key": "BULLISH",
            "evidence": [f"close={bar.close:.2f} > orh_15={orh_f:.2f} + {min_break:.2f}"],
        }
    if bar.close < orl_f - min_break:
        if orb_active == "BEARISH":
            return None
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": orl_f,
            "confirmation_level": orl_f,
            "invalidation_level": orh_f,
            "episode_key": "BEARISH",
            "evidence": [f"close={bar.close:.2f} < orl_15={orl_f:.2f} - {min_break:.2f}"],
        }
    return None


SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="OPENING_RANGE_BREAKOUT",
        setup_group="OPENING_RANGE_BREAKOUT",
        directional_hypothesis="Breakout beyond completed 15m Opening Range High/Low",
        required_regime="ANY",
        required_data=("orh_15", "orl_15", "atr_14"),
        version="1.0.1",
        description="Detects one breakout episode per side outside completed 15m Opening Range.",
    ),
    detect_opening_range_breakout,
)
